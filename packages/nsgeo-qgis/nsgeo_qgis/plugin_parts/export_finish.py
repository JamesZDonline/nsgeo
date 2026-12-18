"""When a Slices export ends: its layers added, the ones it replaced put back.

Holds `ExportJob`, what the Slices page's Export… hands the background task
and needs again when the task ends, and `ExportFinish`, which
`NsgeoPlugin.initGui` builds right after `MagExportFlow`. The Export code in
slice_export_flow.py (`SliceExportFlow`) builds an `ExportJob`, removes the
layers on the files it is about to write, and starts an `ExportTask`
(export_task.py) whose `on_done` calls `finish_export` on the GUI thread.
That adds the new file and its coverage companion through
exported_layers.py's `ExportedLayers`, puts back the layers a cancel or a
failure left out (`restore_layers`, `restore_note`) and says what happened.
`cancel_export` stops the export in flight when the site closes
(`on_site_closed_for_export`, connected to `site_closed`) or the plugin
unloads; `export_epoch` lets an export that started on an earlier site know
it ended on another.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qgis.core import Qgis, QgsMessageLog, QgsRasterLayer

from nsgeo_qgis.export_flow import plain_export_error
from nsgeo_qgis.export_task import ExportResult, WriterPlan, running_export
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.exported_layers import BandTimes, ExportedLayers, norm_path
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slice_export import restore_band_times
from nsgeo_qgis.slices_plan import name_list
from nsgeo_qgis.ui.slices_dock import SlicesDock


@dataclass(frozen=True, eq=False)
class ExportJob:
    """What an export hands the task and what it needs when the task ends."""

    spec: Any
    coverage_spec: Any
    writer_plan: WriterPlan
    n_bands: int
    #: Sets the Temporal Controller up on the added values layer.
    temporal: Callable[[Any], None]
    #: Included grids the site file does not hold, named in the success message.
    left_out: list[str]


class ExportFinish:
    """Ends a Slices export: adds its layers or puts back the ones it replaced, and says so."""

    def __init__(
        self,
        session: SiteSession,
        slices_dock: SlicesDock,
        exported_layers: ExportedLayers,
        band_times: BandTimes,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.slices_dock: SlicesDock | None = slices_dock
        self.exported_layers = exported_layers
        self.band_times = band_times
        self._reporter = reporter
        #: Moves when the site closes or the plugin unloads, so an export that
        #: started on an earlier site knows it ended on another (`finish_export`).
        self.export_epoch = 0

    def dispose(self) -> None:
        """Drop the Slices panel and the session, where `unload` drops the Slices panel."""
        self.slices_dock = None
        self.session = None

    def on_site_closed_for_export(self) -> None:
        try:
            self.cancel_export()
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            self._reporter.message(f"could not cancel the export: {exc}", Qgis.MessageLevel.Warning)

    def cancel_export(self) -> None:
        """Stop the export in flight: the site closed or the plugin unloads.

        The epoch moves first: cancelling a task still queued runs its `on_done`
        at once, inside this call, and it must see the site is gone.
        """
        self.export_epoch += 1
        task = running_export()
        if task is not None:
            task.cancel()

    def finish_export(
        self,
        result: ExportResult,
        job: ExportJob,
        *,
        epoch: int,
        cell: float,
        pixel: float,
        palette: str,
        unipolar: bool,
        counts_palette: str,
        removed: Sequence[tuple[str, Path]] = (),
        own_style: str | None = None,
    ) -> None:
        """The export task's `on_done`, on the GUI thread; it never raises.

        Re-entrant (a queued task cancelled in `cancel_export` lands here at once)
        and re-checks that the site it started on is still open: a cancel landing
        after the task's last check still commits, and then the files stay on disk
        and nothing is added to a closed site.
        """
        try:
            if result.cancelled:
                note = self.restore_note(*self.restore_layers(removed, epoch))
                self._reporter.message(
                    "export cancelled" + (f"; {note}" if note else ""),
                    Qgis.MessageLevel.Warning if "could not" in note else Qgis.MessageLevel.Info,
                )
                return
            if not result.ok and result.values_written:
                self._finish_half_written(
                    result,
                    job,
                    epoch=epoch,
                    palette=palette,
                    unipolar=unipolar,
                    removed=removed,
                    own_style=own_style,
                )
                return
            if not result.ok:
                QgsMessageLog.logMessage(
                    f"export failed: {result.error}", "nsgeo", Qgis.MessageLevel.Warning
                )
                note = self.restore_note(*self.restore_layers(removed, epoch))
                self._reporter.message(
                    f"could not export the GeoTIFF: {plain_export_error(result.error)}"
                    + (f"; {note}" if note else ""),
                    Qgis.MessageLevel.Critical,
                )
                return
            if (
                epoch != self.export_epoch
                or self.session is None
                or not self.session.is_open
                or self.slices_dock is None
            ):
                self._reporter.message(
                    "the export finished after the site was closed; "
                    f"the file is at {result.target}",
                    Qgis.MessageLevel.Warning,
                )
                return
            parts = [
                f"exported {job.n_bands} bands to {result.target} "
                f"({cell:g} m cell, {pixel:g} m pixels)"
            ]
            style_notes: list[str] = []
            problem = self.exported_layers.add_export_layer(
                result.target,
                limit=float(result.limit or 1.0),
                palette=palette,
                unipolar=unipolar,
                temporal=job.temporal,
                notes=style_notes,
                own_style=own_style,
            )
            if problem is not None:
                self._reporter.message(problem, Qgis.MessageLevel.Warning)
            if result.coverage_target is not None:
                # Ruling AH: the companion in its own try, reported on its own terms.
                try:
                    problem = self.exported_layers.add_export_layer(
                        result.coverage_target,
                        limit=float(result.coverage_limit or 1.0),
                        palette=counts_palette,
                        unipolar=True,
                        temporal=None,
                        notes=style_notes,
                    )
                    if problem is not None:
                        raise RuntimeError(problem)
                    parts.append(f"coverage to {result.coverage_target}")
                except Exception as exc:  # noqa: BLE001 -- the values file is already added
                    self._reporter.message(
                        f"the GeoTIFF exported, but the coverage companion at "
                        f"{result.coverage_target} could not be added: {exc}",
                        Qgis.MessageLevel.Warning,
                    )
            if job.left_out:
                parts.append(f"left out {', '.join(job.left_out)}")
            text = ", ".join(parts)
            if style_notes:
                text += ". " + " ".join(style_notes)
            if job.left_out or style_notes:
                self._reporter.message(text, Qgis.MessageLevel.Warning)
            else:
                self._reporter.message(text)
        except Exception as exc:  # noqa: BLE001 -- invisible in a task's finished()
            QgsMessageLog.logMessage(
                f"could not finish the export: {exc}", "nsgeo", Qgis.MessageLevel.Critical
            )
            self._reporter.message(
                "the export was written, but could not be added to the map; "
                "the details are in the QGIS message log.",
                Qgis.MessageLevel.Critical,
            )

    def _finish_half_written(
        self,
        result: ExportResult,
        job: ExportJob,
        *,
        epoch: int,
        palette: str,
        unipolar: bool,
        removed: Sequence[tuple[str, Path]],
        own_style: str | None = None,
    ) -> None:
        """The values file replaced its target but the companion could not be written.

        Says so. The old layer on the values file is not put back (it would read the new
        file with the old style); the new one is added. Layers on the other files, which
        are as they were, are put back.
        """
        QgsMessageLog.logMessage(
            f"export half written: {result.error}", "nsgeo", Qgis.MessageLevel.Warning
        )
        written = norm_path(result.target)
        note = self.restore_note(
            *self.restore_layers([r for r in removed if norm_path(r[1]) != written], epoch)
        )
        text = (
            f"the GeoTIFF was written to {result.target}, but the coverage file could not be: "
            f"{plain_export_error(result.error)}"
        )
        style_notes: list[str] = []
        if (
            epoch == self.export_epoch
            and self.session is not None
            and self.session.is_open
            and self.slices_dock is not None
        ):
            problem = self.exported_layers.add_export_layer(
                result.target,
                limit=float(result.limit or 1.0),
                palette=palette,
                unipolar=unipolar,
                temporal=job.temporal,
                notes=style_notes,
                own_style=own_style,
            )
            text += "; the new layer was added" if problem is None else f"; {problem}"
        if note:
            text += f"; {note}"
        # Style notes are whole sentences ending in a full stop: they go last.
        if style_notes:
            text += ". " + " ".join(style_notes)
        self._reporter.message(text, Qgis.MessageLevel.Warning)

    def restore_layers(
        self, removed: Sequence[tuple[str, Path]], epoch: int | None = None
    ) -> tuple[list[str], list[str], list[str]]:
        """Add back the layers an export removed to replace, from their files.

        Each re-add is on its own `try`, so one failure never stops the rest. Same name; a
        style file beside the file applies as its default style, and the temporal
        properties come from the band windows the file records (`restore_band_times`);
        the layer's place in the group is not reapplied. Returns the names put back, the
        names that could not be (a file gone or unreadable, or an error, logged raw) and
        the names put back without their time slider (a file written before the windows
        were recorded). All are empty when nothing was removed or the site has closed since.
        """
        if (
            not removed
            or (epoch is not None and epoch != self.export_epoch)
            or self.session is None
            or not self.session.is_open
        ):
            return [], [], []
        back: list[str] = []
        lost: list[str] = []
        untimed: list[str] = []
        for name, path in removed:
            try:
                layer = QgsRasterLayer(str(path), name, "gdal") if path.exists() else None
                if layer is None or not layer.isValid():
                    raise OSError(f"{path} is missing or cannot be read as a layer")
                self.exported_layers.add_exported_layer(layer)
                back.append(name)
                restored = restore_band_times(layer, path)
                if restored == "missing":
                    untimed.append(name)
                elif restored == "set":
                    self.band_times.fit_temporal_controller(layer)
            except Exception as exc:  # noqa: BLE001 -- the others still go back
                QgsMessageLog.logMessage(
                    f"could not put the layer {name} back from {path}: {exc}",
                    "nsgeo",
                    Qgis.MessageLevel.Warning,
                )
                lost.append(name)
        return back, lost, untimed

    @staticmethod
    def restore_note(back: Sequence[str], lost: Sequence[str], untimed: Sequence[str] = ()) -> str:
        """The words for a cancel or failure that removed layers: what is back, and what is not."""
        parts = []
        if back:
            parts.append(f"{name_list(back)} {'was' if len(back) == 1 else 'were'} put back")
        if lost:
            parts.append(f"{name_list(lost)} could not be put back; add it again from its file")
        if untimed:
            parts.append(
                f"{name_list(untimed)} {'is' if len(untimed) == 1 else 'are'} back without "
                "the time slider setting, which this older file does not record"
            )
        return "; ".join(parts)
