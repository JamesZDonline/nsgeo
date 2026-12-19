"""The 3D Analysis menu: Surface from picks…, the 3D view and Export for ParaView….

Holds `Analysis3DFlow`, which `NsgeoPlugin.initGui` builds right after
`Scene3D` and connects the menu's three entries, `site_closed` and the
Surfaces panel's three requests (New from selected picks…, Rebuild, and
selecting a surface's picks on the map) to. `new_surface` asks for a name
and settings in ui/new_surface_dialog.py's `NewSurfaceDialog` on the picks
selected on the map, then creates the surface in surfaces.py's `Surfaces`
and builds it. `build_surfaces` builds one grid's surfaces at a time
behind one progress dialog (`_export_progress`), then brings
surface_layers.py's layers and the Surfaces panel in line with the files.
`open_view3d` and `close_view3d` open and close scene3d.py's `Scene3D`.
`export_paraview` asks in ui/paraview_dialog.py's `ParaViewExportDialog`,
writes the grid with paraview_export.py's `ParaViewExport` and, when
asked, starts ParaView on the folder (`launch_paraview`). The messages are
in surface_plan.py and paraview_scene.py.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nsgeo.model import is_cut_key
from qgis.core import Qgis, QgsSettings
from qgis.PyQt.QtCore import QCoreApplication, QProcess, QProcessEnvironment, Qt
from qgis.PyQt.QtWidgets import QDialog, QProgressDialog

from nsgeo_qgis.export_task import running_export
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.paraview_export import ParaViewExport, ParaViewExportCancelled
from nsgeo_qgis.paraview_scene import (
    CANCELLED_MESSAGE,
    exported_message,
    how_to_open_message,
    launch_failed_message,
)
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.scene3d import Scene3D
from nsgeo_qgis.scene3d_plan import VIEW_FAILED
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.surface_layers import SurfaceLayers
from nsgeo_qgis.surface_plan import (
    EXPORT_RUNNING,
    PREPARING_LINES,
    build_failure_text,
    build_outcome,
    build_title,
    resolution_hint,
    selection_label,
    skipped_surfaces_text,
    write_failure_text,
)
from nsgeo_qgis.surfaces import Surfaces
from nsgeo_qgis.ui.busy import busy_cursor
from nsgeo_qgis.ui.new_surface_dialog import NewSurfaceDialog
from nsgeo_qgis.ui.paraview_dialog import ParaViewExportDialog
from nsgeo_qgis.ui.site_scope import source_keys
from nsgeo_qgis.ui.slices_dock import SlicesDock
from nsgeo_qgis.ui.surfaces_dock import SurfacesDock

#: The ParaView program the export dialog last used (profile settings, like the tabbing
#: keys in plugin_parts/panel_layout.py).
_PARAVIEW_KEY = "nsgeo/paraviewPath"


def launch_paraview(paraview: str, folder: Path) -> bool:
    """Start ParaView detached on `folder`'s scene script. It works in the folder's PARENT and
    is told the folder by NSGEO_SCENE_DIR (open_scene.py reads it when ParaView gives it no
    `__file__`): Windows will not rename a folder that a program has as its working
    directory, and a re-export swaps the folder. False when `paraview` is empty, is not an
    executable file, or would not start."""
    if not paraview or not (os.path.isfile(paraview) and os.access(paraview, os.X_OK)):
        return False
    process = QProcess()
    process.setProgram(paraview)
    process.setArguments([f"--script={folder / 'open_scene.py'}"])
    process.setWorkingDirectory(str(Path(folder).parent))
    env = QProcessEnvironment.systemEnvironment()
    env.insert("NSGEO_SCENE_DIR", str(folder))
    process.setProcessEnvironment(env)
    started = process.startDetached()
    # PyQt5 and PyQt6 return (started, pid) for this overload.
    return bool(started[0] if isinstance(started, tuple) else started)


class Analysis3DFlow:
    """Surfaces from picks, the 3D view and the export for ParaView."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        layers: SiteLayers,
        slices_dock: SlicesDock,
        surfaces: Surfaces,
        surface_layers: SurfaceLayers,
        scene3d: Scene3D,
        export_for: Callable[[], ParaViewExport],
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.layers: SiteLayers | None = layers
        self.slices_dock: SlicesDock | None = slices_dock
        self.surfaces: Surfaces | None = surfaces
        self.surface_layers: SurfaceLayers | None = surface_layers
        self.scene3d: Scene3D | None = scene3d
        #: The export a surface's resolution hint is read from: the plugin's
        #: `_surface_export`, the factory `Surfaces` and `Scene3D` are given too.
        self.export_for = export_for
        #: The Surfaces panel, refreshed after a build. Built after this part:
        #: `NsgeoPlugin.initGui` sets it.
        self.surfaces_dock: SurfacesDock | None = None
        self._reporter = reporter

    def dispose(self) -> None:
        """Drop the 3-D view, the panels, the surfaces and their layers, the site's layers
        and the session, where `unload` drops the 3-D view."""
        self.scene3d = None
        self.slices_dock = None
        self.surfaces_dock = None
        self.surface_layers = None
        self.surfaces = None
        self.layers = None
        self.session = None

    def open_view3d(self) -> None:
        """Open QGIS's 3-D view of the Slices panel's grid; say why when it cannot."""
        try:
            if self.scene3d is None:
                return
            self.scene3d.open()
        except (ValueError, RuntimeError) as exc:
            self._reporter.message(str(exc), Qgis.MessageLevel.Warning)
        except Exception as exc:  # noqa: BLE001 -- a QAction.triggered slot
            self._reporter.message(VIEW_FAILED.format(error=exc), Qgis.MessageLevel.Critical)

    def close_view3d(self, *_: Any) -> None:
        try:
            if self.scene3d is not None:
                self.scene3d.close()
        except Exception as exc:  # noqa: BLE001 -- a slot on session.site_closed
            _log(f"could not close the 3-D view: {exc}")

    def _export_progress(
        self, title: str, total: int, *, show_now: bool = False
    ) -> tuple[Callable[[int, int], bool], Any]:
        """A cancellable progress dialog and the callback an exporter calls (the ParaView
        export's, which passes `show_now`).

        Window-modal, so the map stays alive but the dock cannot be driven mid-export. It is
        shown, never `exec()`'d: the export runs on the GUI thread, so nothing paints and no
        Cancel is heard except when the callback processes events. `setValue` alone is not
        enough: the dialog's own show timer cannot fire while the GUI thread is busy. So with
        `show_now` the callback shows the dialog at its first call (`done == 0`), before
        anything slow, and from then on processes events itself whenever the dialog is
        visible, which paints it and hears a Cancel. Without `show_now` the dialog shows
        only after the 500 ms minimum duration, so a quick export flashes nothing; the
        callback processes events from the call that shows it on.

        The callback returns False once the user has cancelled. The caller closes the
        dialog, in a `finally`.
        """
        dialog = QProgressDialog(title, "Cancel", 0, total, self.iface.mainWindow())
        dialog.setWindowTitle(title)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(500)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)

        def callback(done: int, of: int) -> bool:
            if of != dialog.maximum():
                dialog.setMaximum(of)
            if show_now and done == 0:
                dialog.show()
            dialog.setValue(done)
            if dialog.isVisible():
                QCoreApplication.processEvents()  # paint, and hear a Cancel
            return not dialog.wasCanceled()

        return callback, dialog

    def export_paraview(self) -> None:
        """The 3D Analysis menu's Export for ParaView… (#227): the dialog, then the export
        behind the progress dialog, then (when asked) ParaView on the folder (M16 A)."""
        try:
            if self.session is None or not self.session.is_open or self.slices_dock is None:
                return
            if running_export() is not None:
                self._reporter.message(
                    "an export is already running; wait for it to finish, "
                    "or cancel it in the task list.",
                    Qgis.MessageLevel.Warning,
                )
                return
            dock = self.slices_dock
            session = self.session
            export = ParaViewExport(session, dock, self.surfaces)
            grids = [g.id for g in session.site.grids if source_keys(session, g.id)]
            if not grids:
                self._reporter.message(
                    "no grid has lines to export for ParaView.", Qgis.MessageLevel.Warning
                )
                return
            settings = QgsSettings()
            dialog = ParaViewExportDialog(
                grids,
                dock.grid_combo.currentText(),
                export.defaults,
                export.summary,
                str(settings.value(_PARAVIEW_KEY, "") or ""),
                hints_for=export.panel_values,
                parent=self.iface.mainWindow(),
            )
            try:
                accepted = dialog.exec() == QDialog.DialogCode.Accepted
                grid_id, choice = dialog.grid_id(), dialog.choice()
                paraview, open_after = dialog.paraview_path(), dialog.open_after()
            finally:
                dialog.deleteLater()
            if not accepted:
                return
            session.slice_choices.remember_volume(grid_id, **choice.to_record())
            settings.setValue(_PARAVIEW_KEY, paraview)
            title = "Exporting for ParaView"
            progress, bar = self._export_progress(title, 0, show_now=True)
            try:
                # Preparing the lines (when the panel is not on this source) makes no progress
                # calls for a while and takes no input: say so, and show the dialog at once.
                bar.setLabelText("Preparing lines\u2026")
                progress(0, 0)

                def counted(done: int, total: int) -> bool:
                    if done > 0 and bar.labelText() != title:
                        bar.setLabelText(title)
                    return progress(done, total)

                with busy_cursor(), dock.refining_paused():
                    folder = export.run(grid_id, choice, progress=counted, paraview_path=paraview)
            except ParaViewExportCancelled:
                self._reporter.message(CANCELLED_MESSAGE)
                return
            except (RuntimeError, ValueError) as exc:
                self._reporter.message(str(exc), Qgis.MessageLevel.Warning)
                return
            finally:
                bar.close()
                bar.deleteLater()
            windows = sys.platform.startswith("win")
            skipped = list(export.skipped_lines)
            # Surfaces the scene could not take are named in the same message.
            left_out = skipped_surfaces_text(export.skipped_surfaces)
            extra = f" {left_out}" if left_out else ""
            level = Qgis.MessageLevel.Warning if skipped or left_out else Qgis.MessageLevel.Info
            if not paraview:
                self._reporter.message(
                    how_to_open_message(grid_id, folder, windows=windows, skipped=skipped) + extra,
                    level,
                )
            elif open_after and not launch_paraview(paraview, folder):
                self._reporter.message(
                    launch_failed_message(
                        grid_id, folder, paraview, windows=windows, skipped=skipped
                    )
                    + extra,
                    Qgis.MessageLevel.Warning,
                )
            else:
                self._reporter.message(exported_message(grid_id, folder, skipped) + extra, level)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not export for ParaView: {exc}", Qgis.MessageLevel.Critical
            )

    def select_picks(self, fids: list[int]) -> None:
        """Select these picks on the picks layer, as QGIS's Select tool would."""
        try:
            if self.layers is not None:
                self.layers.select_picks(fids)
        except Exception as exc:  # noqa: BLE001 -- a Qt slot
            self._reporter.message(f"could not select the picks: {exc}", Qgis.MessageLevel.Warning)

    def new_surface(self, *_checked: Any) -> None:
        """ "Surface from picks…": the New surface dialog on the picks selected on the map, then
        create the surface and build it."""
        try:
            if (
                self.session is None
                or not self.session.is_open
                or self.surfaces is None
                or self.layers is None
            ):
                return
            fids = self.layers.selected_pick_ids()
            check = self.surfaces.check(fids)
            labels = []
            cut_names = []
            deleted_cuts = set()
            for row in self.layers.pick_rows(fids):
                # A pick on a line no longer in the site has no label: the check says why it
                # cannot be used. A cut is named as a cut, apart from the lines.
                key = row.pick.line_key
                if is_cut_key(key) and key not in self.session.cut_keys():
                    deleted_cuts.add(key)
                    continue
                with contextlib.suppress(KeyError):
                    (cut_names if is_cut_key(key) else labels).append(self.surfaces.line_label(key))
            hint = resolution_hint(None)
            if check.grid_id is not None:
                try:
                    choice = self.export_for().defaults(check.grid_id)
                    hint = resolution_hint(check.grid_id, choice.cell, choice.dz_ns)
                except (KeyError, ValueError, RuntimeError):
                    pass  # the generic line; the build will say what is wrong
            dialog = NewSurfaceDialog(
                check,
                selection_label(check.n, check.grid_id, labels, cut_names, len(deleted_cuts)),
                self.iface.mainWindow(),
                taken=[r.name for r in self.surfaces.records()],
                hint=hint,
            )
            try:
                accepted = dialog.exec() == QDialog.DialogCode.Accepted
                name, settings = dialog.name(), dialog.settings()
            finally:
                dialog.deleteLater()
            if not accepted:
                return
            try:
                record = self.surfaces.create(name, fids, settings)
            except (ValueError, RuntimeError) as exc:
                self._reporter.message(write_failure_text(str(exc)), Qgis.MessageLevel.Warning)
                return
            self.build_surfaces([record.feature_id])
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not make a surface: {exc}", Qgis.MessageLevel.Critical)

    def build_surfaces(self, feature_ids: list[str]) -> None:
        """Build the surfaces of `feature_ids`, one grid's at a time, under one progress dialog
        (Rebuild with surfaces of several grids is several builds)."""
        try:
            if (
                self.session is None
                or self.surfaces is None
                or self.slices_dock is None
                or not feature_ids
            ):
                return
            if running_export() is not None:
                self._reporter.message(EXPORT_RUNNING, Qgis.MessageLevel.Warning)
                return
            surfaces, dock = self.surfaces, self.slices_dock
            records = {r.feature_id: r for r in surfaces.records()}
            groups: dict[str, list[str]] = {}
            for fid in dict.fromkeys(feature_ids):
                if fid in records:
                    groups.setdefault(records[fid].grid_id, []).append(fid)
            if not groups:
                return
            title = build_title([records[f].name for g in groups.values() for f in g])
            progress, bar = self._export_progress(title, 100, show_now=True)
            done: list[Any] = []
            failures: list[str] = []
            cancelled = False
            try:
                bar.setLabelText(PREPARING_LINES)
                progress(0, 100)

                def one_group(index: int) -> Callable[[int, int], bool]:
                    def part(at: int, of: int) -> bool:
                        if at > 0 and bar.labelText() != title:
                            bar.setLabelText(title)
                        return progress(int((index * of + at) * 100 / (len(groups) * of)), 100)

                    return part

                with busy_cursor(), dock.refining_paused():
                    for index, group in enumerate(groups.values()):
                        try:
                            done += surfaces.build(group, progress=one_group(index))
                            failures += surfaces.refused  # skipped, the rest were built
                        except ParaViewExportCancelled:
                            cancelled = True
                            break
                        except Exception as exc:  # noqa: BLE001 -- each grid reports its own
                            names = [records[f].name for f in group]
                            failures.append(build_failure_text(names, exc))
            finally:
                bar.close()
                bar.deleteLater()
                self._after_surface_build()
            self._report_surface_build(done, failures, cancelled)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not build the surfaces: {exc}", Qgis.MessageLevel.Critical
            )

    def _after_surface_build(self) -> None:
        """Whatever a build did (all, part, nothing), bring the map and the panel in line with
        the files on disk. A sync owed during a build is deferred, never self-triggered."""
        for step in (
            self.surface_layers.sync if self.surface_layers is not None else None,
            self.surfaces_dock.refresh if self.surfaces_dock is not None else None,
        ):
            try:
                if step is not None:
                    step()
            except Exception as exc:  # noqa: BLE001 -- runs in a finally; never mask the build
                self._reporter.message(
                    f"could not update the surfaces: {exc}", Qgis.MessageLevel.Warning
                )

    def _report_surface_build(self, done: list[Any], failures: list[str], cancelled: bool) -> None:
        for built in done:
            text, warn = build_outcome(built.name, built.report)
            self._reporter.message(
                text, Qgis.MessageLevel.Warning if warn else Qgis.MessageLevel.Info, duration=0
            )
        for text in failures:
            self._reporter.message(text, Qgis.MessageLevel.Warning, duration=0)
        if cancelled:
            self._reporter.message(CANCELLED_MESSAGE)
