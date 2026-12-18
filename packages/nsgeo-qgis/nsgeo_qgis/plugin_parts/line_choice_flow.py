"""The Slices page's Choose… lines dialog.

Holds `LineChoiceFlow`, which `NsgeoPlugin.initGui` builds right after the
Slices panel and connects that panel's `choose_lines_requested` to. It opens
the modeless `LineChoiceDialog` (ui/line_choice_dialog.py) for the grid the
Slices panel names (This grid's, or the site list's selected row), one at a
time, and on OK hands the ticked lines back to the panel for that grid
(ui/slices_dock.py's `set_included_for`).

Its slots guard their bodies, and its dialog is modeless, as plugin.py's
module docstring explains; "the module docstring" in the comments below
means that one.
"""

from __future__ import annotations

from typing import Any

from qgis.core import Qgis
from qgis.PyQt.QtWidgets import QDialog

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.line_choice_dialog import LineChoiceDialog
from nsgeo_qgis.ui.slices_dock import SlicesDock


class LineChoiceFlow:
    """Opens the Choose… lines dialog the Slices panel asks for, and applies its OK."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        slices_dock: SlicesDock,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.slices_dock: SlicesDock | None = slices_dock
        self._reporter = reporter
        #: The open Choose… lines dialog; `unload` rejects it.
        self.line_choice_dialog: LineChoiceDialog | None = None

    def dispose(self) -> None:
        """Drop the Slices panel and the session, where `unload` drops the Slices panel."""
        self.slices_dock = None
        self.session = None

    def open_line_choice_dialog(self) -> None:
        """Spec 9.1's one dialog. Modeless, like every dialog here.

        A single tracking slot, so a second `Choose...` does not stack a
        dialog on top of the first; the result is committed on `finished`
        rather than after a blocking call, and the dock is re-read then
        rather than captured now, because the site can change while this
        is open. Follows `AddDataFlow.open_add_data_dialog` exactly -- fix round 1, M4:
        an earlier version of this method omitted `destroyed.connect(...)`
        (a dialog destroyed some other way then leaves
        `self.line_choice_dialog` pointing at a dead wrapper, wedging the
        re-open branch below and making `unload()`'s own `reject()` raise
        mid-teardown -- see `GridDialogFlow.open_grid_dialog`'s `clear_if_current` for the
        same reasoning) and the `show()`/`raise_()`/`activateWindow()` set
        both other dialogs here use on every path, not just some of them.

        M12: the grid is `dock.line_choice_grid()` -- This grid's, or the
        site list's selected row -- and the result is committed through
        `dock.set_included_for`, which in site scope re-prepares that grid
        only.

        `finished` re-checks the dock's CURRENT grid against `grid_id`
        (fix round 3, Ruling Z): the dialog is modeless and binds
        `grid_id` once, at open time, but nothing stops the user from
        changing the Source group's own grid combo while it sits open.
        Without this check, accepting after such a change commits the
        OLD grid's keys against the NEW grid's frame -- bringing back
        both `6 of 3 included` and the silent trace drop Ruling U's own
        scoping exists to remove, just reached one step later than a
        cross-grid pick in the dialog itself would have.

        In This grid scope only (M12 final review M1). In site scope the
        choice is the grid's own remembered source, which
        `set_included_for` addresses by id, and the dialog names the grid
        it is for: a row selected meanwhile is no reason to throw the
        choice away, so it is applied to the grid it was opened for.
        """
        try:
            if self.session is None or not self.session.is_open or self.slices_dock is None:
                return
            # M12: This grid's grid, or the site list's selected row.
            grid_id = self.slices_dock.line_choice_grid()
            if not grid_id:
                self._reporter.message(
                    "Choose a grid before choosing lines.", Qgis.MessageLevel.Warning
                )
                return
            if self.line_choice_dialog is not None:
                self.line_choice_dialog.show()
                self.line_choice_dialog.raise_()
                self.line_choice_dialog.activateWindow()
                return
            dock = self.slices_dock
            dialog = LineChoiceDialog(
                self.session, grid_id, dock.line_choice_keys(grid_id), self.iface.mainWindow()
            )

            def finished(result: int) -> None:
                try:
                    if result == QDialog.DialogCode.Accepted and self.slices_dock is not None:
                        if (
                            self.slices_dock.scope() == "grid"
                            and self.slices_dock.line_choice_grid() != grid_id
                        ):
                            self._reporter.message(
                                "the grid changed while choosing lines; "
                                "the line choice was not applied",
                                Qgis.MessageLevel.Warning,
                            )
                        else:
                            self.slices_dock.set_included_for(grid_id, dialog.included_keys())
                except Exception as exc:  # noqa: BLE001 -- a slot on finished
                    self._reporter.message(
                        f"could not apply the line choice: {exc}", Qgis.MessageLevel.Warning
                    )
                finally:
                    dialog.deleteLater()
                    self.line_choice_dialog = None

            def clear_if_current() -> None:
                # Same reasoning as GridDialogFlow.open_grid_dialog()/
                # AddDataFlow.open_add_data_dialog()'s own clear_if_current: only
                # compare identity, never touch `dialog` (already gone by the time
                # destroyed() fires), and only clear the tracker if it still points
                # at THIS dialog.
                if self.line_choice_dialog is dialog:
                    self.line_choice_dialog = None

            dialog.finished.connect(finished)
            dialog.destroyed.connect(clear_if_current)
            self.line_choice_dialog = dialog
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not open the line chooser: {exc}", Qgis.MessageLevel.Critical
            )
