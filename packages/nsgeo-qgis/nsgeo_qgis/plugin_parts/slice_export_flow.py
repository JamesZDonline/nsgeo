"""The Slices page's Save cube… and Export GeoTIFF…: a cube to a file, slices to a GeoTIFF.

Holds `SliceExportFlow`, which `NsgeoPlugin.initGui` builds right after
`ExportFinish` and connects the Slices panel's `save_cube_requested` and
`export_requested` to. `save_cube` writes the cube the panel holds to an
`.npz` file and records its recipe in the site (slice_export.py's
`save_cube_npz` and `cube_record`). `export_geotiff` asks for the file, the
export cell and the pixel in ui/export_dialog.py's `ExportDialog`, for This
grid (`_export_grid`) or the whole site (`_export_site`), with previews from
export_flow.py. It removes the layers on the files it is about to write,
then starts export_task.py's `ExportTask` in the background; what happens
when that task ends is in export_finish.py (`ExportFinish.finish_export`).
The snapshot the task works from is taken by slice_export.py's
`grid_export_job` and site_export.py's `site_export_job`.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from nsgeo.processing import time_base_of
from nsgeo.project import line_key
from nsgeo.render import PercentileClip, UnipolarClip, colormap_names
from nsgeo.slices import plan_windows
from qgis.core import Qgis, QgsMessageLog
from qgis.PyQt.QtWidgets import QDialog, QFileDialog

from nsgeo_qgis.export_flow import CountsClip, grid_preview, site_preview
from nsgeo_qgis.export_task import (
    ExportResult,
    ExportTask,
    WriterPlan,
    running_export,
    start_export,
)
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.export_finish import ExportFinish, ExportJob
from nsgeo_qgis.plugin_parts.exported_layers import norm_path
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.site_export import (
    GeoTiffSiteWriter,
    apply_site_temporal_properties,
    band_window_ns,
    site_export_job,
)
from nsgeo_qgis.slice_export import (
    GeoTiffSliceWriter,
    apply_temporal_properties,
    coverage_path,
    cube_record,
    grid_export_job,
    save_cube_npz,
    window_ns,
)
from nsgeo_qgis.slice_layer import SliceLayer
from nsgeo_qgis.slices_plan import smallest_safe_cell
from nsgeo_qgis.ui.export_dialog import ExportDialog
from nsgeo_qgis.ui.slices_dock import SlicesDock


class SliceExportFlow:
    """Saves the Slices panel's cube, and exports its slices as a GeoTIFF in the background."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        layers: SiteLayers,
        slices_dock: SlicesDock,
        slice_layer: SliceLayer,
        export_finish: ExportFinish,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.layers: SiteLayers | None = layers
        self.slices_dock: SlicesDock | None = slices_dock
        self.slice_layer: SliceLayer | None = slice_layer
        self.export_finish = export_finish
        self._reporter = reporter

    def dispose(self) -> None:
        """Drop the Slices panel, the slice layer, the layers and the session, where
        `unload` drops the Slices panel."""
        self.slices_dock = None
        self.slice_layer = None
        self.layers = None
        self.session = None

    def save_cube(self) -> None:
        """`SlicesDock.save_cube_requested`: write the resident cube to
        `.npz` and record its recipe in `site.cubes`.

        `QFileDialog.getSaveFileName` defaults into `session.root /
        "slices"`, the same directory a plain "cube.npz" would land in --
        `save_cube_npz`/`save_cube` (M10) create it on demand, so this
        need not exist yet.

        Validated with `line_key` BEFORE anything is written (Task 6 fix
        round 1, "also fold in"): the earlier version called
        `save_cube_npz` first and let `cube_record`'s own `line_key` call
        raise second, which meant an out-of-tree destination built the
        whole cube and compressed it to disk before refusing -- real
        work for a save that was always going to be rejected. `root` and
        the raised `ProjectError` are identical either way; only the
        order changed.

        The cube id is `<grid_id>__<name>`, `name` being the stem of the
        file numpy ACTUALLY wrote (Important 1, same fix round) --
        `written.stem`, not `Path(path).stem`. `store.npz_path`'s
        own docstring names exactly this hazard: a user-typed name with a
        dot that is not an extension (a version tag, e.g. "cube.v1")
        keeps that dot in the file numpy writes ("cube.v1.npz") but the
        RAW dialog string's stem does not agree with it in general --
        and, worse, two such saves ("cube.v1", "cube.v2") used to collide
        on the SAME id ("A__cube"), so the second save silently replaced
        the first record while leaving both `.npz` files on disk, one of
        them now orphaned with no recipe pointing at it.

        A `QAction`-style guarded slot (see the module docstring): every
        failure -- a save outside the project tree, a full disk, a
        cube with no resident geometry -- is reported through
        `message()` rather than left to escape into stderr.
        """
        assert self.session is not None
        try:
            if not self.session.is_open or self.slices_dock is None:
                return
            dock = self.slices_dock
            engine = dock.engine
            if not engine.is_prepared or engine.choice is None:
                self._reporter.message(
                    "prepare a slice source before saving a cube.", Qgis.MessageLevel.Warning
                )
                return
            default_path = self.session.root / "slices" / "cube.npz"
            path, _ = QFileDialog.getSaveFileName(
                self.iface.mainWindow(), "Save cube", str(default_path), "nsgeo cube (*.npz)"
            )
            if not path:
                return
            root = self.session.root
            line_key(Path(path), root)  # raises ProjectError early; see the docstring above
            written = save_cube_npz(engine, Path(path))
            # Task 7: `dock.view_settings()`, not a second, independent
            # construction of the same six values -- the dock is the one
            # place they are actually held, and it is also `restore_cube`'s
            # own inverse (`apply_view`), so the two cannot drift apart.
            record = cube_record(
                self.session,
                engine.choice,
                engine.frame,
                engine.z,
                dock.view_settings(),
                written,
                line_keys=engine.provenance().line_keys,
                time_base=time_base_of(engine.provenance().steps),
            )
            cube_id = f"{engine.choice.grid_id}__{written.stem}"
            self.session.record_cube(cube_id, record)
            # Task 7: the new record is a candidate `cube_combo` selection
            # the instant it exists, and `refresh_cube_combo` is the same
            # guarded refill `rebuild_source` already uses for `site_opened`
            # -- this is simply the other moment `cubes` changes.
            # Fix round 1, Minor: `select=cube_id` so the combo names the
            # record that now exactly matches what is on screen, rather
            # than sitting on "(unsaved)" immediately after a save.
            dock.refresh_cube_combo(select=cube_id)
            self._reporter.message(f"cube saved as {cube_id!r} ({record['array']!r})")
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not save the cube: {exc}", Qgis.MessageLevel.Critical)

    def export_geotiff(self) -> None:
        """`SlicesDock.export_requested`: the export dialog, then the export in the
        background, for This grid or for the whole site.

        The dialog sets the file, the export cell and the export pixel and refuses
        what does not fit; everything else comes from the panel as it is now
        (`thickness_step_levels`, `_resolved_velocity`, the finish, the
        normalisation, the gains, the coverage toggle). Nothing is solved here: a
        snapshot of the engines is taken on this thread (`grid_export_job`,
        `site_export_job`) and an `ExportTask` makes the bands off it, so the live
        view stays usable. `ExportFinish.finish_export` adds the layers when it ends.
        """
        assert self.session is not None
        try:
            if not self.session.is_open or self.slices_dock is None:
                return
            if running_export() is not None:
                self._reporter.message(
                    "an export is already running; wait for it to finish, "
                    "or cancel it in the task list.",
                    Qgis.MessageLevel.Warning,
                )
                return
            if self.slices_dock.scope() == "site":
                self._export_site()
            else:
                self._export_grid()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not export the GeoTIFF: {exc}", Qgis.MessageLevel.Critical
            )

    def _export_grid(self) -> None:
        """`export_geotiff` for This grid (see there)."""
        assert self.session is not None and self.slices_dock is not None
        dock = self.slices_dock
        engine = dock.engine
        if not engine.is_prepared or engine.frame is None or engine.z is None:
            self._reporter.message(
                "prepare a slice source before exporting.", Qgis.MessageLevel.Warning
            )
            return
        thickness_levels, step_levels = dock.thickness_step_levels()
        _grid_id, velocity = dock._resolved_velocity()
        finish = dock.slice_finish()
        coverage = dock.coverage_check.isChecked()
        z = engine.z
        windows = tuple(
            window_ns(z, window) for window in plan_windows(z, thickness_levels, step_levels)
        )
        grid = self.session.grid(engine.choice.grid_id)  # type: ignore[union-attr]
        live_cell = engine.frame.cell

        def build(cell: float, pixel: float) -> ExportJob:
            job = grid_export_job(
                engine,
                thickness_levels,
                step_levels,
                velocity,
                finish,
                cell,
                pixel,
                coverage=coverage,
            )
            return ExportJob(
                spec=job.spec,
                coverage_spec=job.coverage_spec,
                writer_plan=WriterPlan(
                    GeoTiffSliceWriter(),
                    job.plan,
                    job.coverage_plan,
                    self._clip(dock.source_unipolar()),
                    CountsClip(),
                ),
                n_bands=len(job.plan.bands),
                temporal=lambda layer: apply_temporal_properties(layer, job.plan),
                left_out=[],
            )

        self._export_dialog(
            title="Export GeoTIFF",
            task_name="GeoTIFF",
            default=self.session.root / "slices" / "cube.tif",
            preview=grid_preview(engine, windows, finish=finish, coverage=coverage),
            floor=smallest_safe_cell(grid.size_x, grid.size_y),
            live_cell=live_cell,
            build=build,
            dock=dock,
            coverage=coverage,
        )

    def _export_site(self) -> None:
        """`export_geotiff` in site scope: one GeoTIFF over every included grid.

        Ruling T4-a: no grid is left out silently. The button is disabled while an
        included grid prepares (the dock), and the message names any included grid
        the file does not hold, and so does the file (Ruling F-2,
        `NSGEO_SITE_LEFT_OUT`). A preview site exports at full detail: the export has
        its own lattice at the export cell.
        """
        assert self.session is not None and self.slices_dock is not None
        dock = self.slices_dock
        site = dock.site_engine
        # The button's own rule (T4-a), which this is reachable without: an included
        # grid still queued or preparing. Not `is_running`, which a grid left out whose
        # cancelled read runs on also holds, while the button is enabled.
        if dock.site_export_busy():
            self._reporter.message(
                "wait until the site's grids finish preparing, then export.",
                Qgis.MessageLevel.Warning,
            )
            return
        if not site.ready_grids or site.lattice is None or site.site_z is None:
            self._reporter.message(
                "prepare the site's grids before exporting.", Qgis.MessageLevel.Warning
            )
            return
        thickness_levels, step_levels = dock.thickness_step_levels()
        method = dock.normalisation_panel.method()
        finish = dock.site_finish.value()
        gains = dock.site_gains()
        velocities = dock.site_velocities()
        left_out_states = dock.site_left_out_states()
        left_out = dock.site_left_out()
        coverage = dock.coverage_check.isChecked()
        site_z = site.site_z
        windows = tuple(
            band_window_ns(site_z, window)
            for window in plan_windows(site_z, thickness_levels, step_levels)
        )
        grids = [self.session.grid(g) for g in site.ready_grids]
        # The site's own picture pixel, which is the cell it is drawn at. Not the Cell size
        # box: that can still show a value a refused resolution left behind.
        full = site.full_lattice
        live_cell = full.pixel if full is not None else dock.cell_spin.value()

        def build(cell: float, pixel: float) -> ExportJob:
            job = site_export_job(
                site,
                thickness_levels,
                step_levels,
                cell,
                pixel,
                method=method,
                finish=finish,
                gains=gains,
                velocities=velocities,
                left_out=left_out_states,
                coverage=coverage,
            )
            return ExportJob(
                spec=job.spec,
                coverage_spec=job.coverage_spec,
                writer_plan=WriterPlan(
                    GeoTiffSiteWriter(),
                    job.plan,
                    job.coverage_plan,
                    self._clip(dock.source_unipolar()),
                    CountsClip(),
                ),
                n_bands=len(job.plan.bands),
                temporal=lambda layer: apply_site_temporal_properties(layer, job.plan),
                left_out=left_out,
            )

        self._export_dialog(
            title="Export site GeoTIFF",
            task_name="site GeoTIFF",
            default=self.session.root / "slices" / "site.tif",
            preview=site_preview(
                site,
                windows,
                method=method,
                finish=finish,
                gains=gains,
                coverage=coverage,
                normalisation=dock.normalisation_panel.method_combo.currentText().lower(),
            ),
            floor=max(smallest_safe_cell(g.size_x, g.size_y) for g in grids),
            live_cell=live_cell,
            build=build,
            dock=dock,
            coverage=coverage,
        )

    def _export_own_style(self, dock: SlicesDock) -> str | None:
        """The user's own colours for an export's style file (#180), or None
        for the plugin's: as the slice shows them now (this slice's computed
        range included), else as remembered (Show coverage is on)."""
        if not dock.own_colours_on():
            return None
        shown = self.slice_layer.own_style_now() if self.slice_layer is not None else None
        return shown if shown is not None else dock.own_style()

    @staticmethod
    def _clip(unipolar: bool) -> Any:
        """The stretch rule of the panel's own view (`display_limit`)."""
        return UnipolarClip() if unipolar else PercentileClip()

    def _export_dialog(
        self,
        *,
        title: str,
        task_name: str,
        default: Path,
        preview: Callable[[float, float], Any],
        floor: float,
        live_cell: float,
        build: Callable[[float, float], ExportJob],
        dock: SlicesDock,
        coverage: bool,
    ) -> None:
        """Ask for the file, the export cell and the pixel; then start the task.

        Modal (`exec()`), `deleteLater` in a `finally`. A layer the target (or its
        style file or companion) is already open as is removed here, BEFORE the
        task starts (Windows locks open files) and added again by `ExportFinish.finish_export`.
        """
        assert self.session is not None
        dialog = ExportDialog(
            preview,
            cell_floor=floor,
            live_cell=live_cell,
            default_path=str(default),
            project=self.layers.project,
            parent=self.iface.mainWindow(),
            writes_coverage=coverage,
        )
        dialog.setWindowTitle(title)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            choice = dialog.result_settings()
            replaced = dialog.layers_to_replace()
        finally:
            dialog.deleteLater()
        target = choice.path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QgsMessageLog.logMessage(
                f"could not create {target.parent}: {exc}", "nsgeo", Qgis.MessageLevel.Warning
            )
            self._reporter.message(
                f"could not create the folder {target.parent}; choose another place to save.",
                Qgis.MessageLevel.Critical,
            )
            return
        job = build(choice.cell, choice.pixel)
        coverage_target = coverage_path(target) if job.coverage_spec is not None else None
        # Only the layers on files THIS export writes (values, companion when asked, and
        # their style files) go; the others stay. What goes is remembered by name and file
        # (never held as a layer: a held layer keeps its file open) so a cancel or a
        # failure can add it back from the unchanged file.
        written = {norm_path(p) for p in (target, target.with_suffix(".qml"))}
        if coverage_target is not None:
            written |= {
                norm_path(coverage_target),
                norm_path(coverage_target.with_suffix(".qml")),
            }
        removed: list[tuple[str, Path]] = []
        for layer in replaced:
            source = layer.source().split("|")[0]
            if norm_path(source) in written:
                removed.append((layer.name(), Path(source)))
                self.layers.project.removeMapLayer(layer.id())
        epoch = self.export_finish.export_epoch
        palette = dock.palette_combo.currentText()
        unipolar = dock.source_unipolar()
        counts_palette = palette if palette in colormap_names(unipolar=True) else "amp_black_high"
        own_style = self._export_own_style(dock)

        def on_done(result: ExportResult) -> None:
            try:
                self.export_finish.finish_export(
                    result,
                    job,
                    epoch=epoch,
                    cell=choice.cell,
                    pixel=choice.pixel,
                    palette=palette,
                    unipolar=unipolar,
                    counts_palette=counts_palette,
                    removed=removed,
                    own_style=own_style,
                )
            finally:
                self._offer_export()

        task = ExportTask(
            f"Export {task_name}",
            job.spec,
            job.writer_plan,
            target,
            job.coverage_spec,
            coverage_target,
            on_done,
            what=task_name,
        )
        if not start_export(task):
            note = self.export_finish.restore_note(*self.export_finish.restore_layers(removed))
            self._reporter.message(
                "an export is already running; wait for it to finish, "
                "or cancel it in the task list." + (f" {note}." if note else ""),
                Qgis.MessageLevel.Warning,
            )
            return
        self._offer_export()
        self._reporter.message(
            f"exporting {task_name}: you can keep working; "
            "it is in the task list at the bottom right."
        )

    def _offer_export(self) -> None:
        """Re-read the Export button's rule when an export starts or ends: it is
        greyed while one runs (walkthrough, #193). Never raises: it runs in an
        export's `on_done`."""
        try:
            if self.slices_dock is not None:
                self.slices_dock.update_export_button()
        except Exception as exc:  # noqa: BLE001 -- reached from a task's finished()
            QgsMessageLog.logMessage(
                f"could not update the Export button: {exc}", "nsgeo", Qgis.MessageLevel.Warning
            )
