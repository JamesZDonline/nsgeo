"""Survey's line edits: Edit lines…, Move to grid and Set destagger….

Holds `LineEditsFlow`, which `NsgeoPlugin.initGui` builds just before the
Survey panel and connects the Survey panel's `edit_lines_requested`,
`move_lines_requested` and `destagger_requested` to. Edit lines… opens the
modeless `EditLinesDialog` (ui/edit_lines_dialog.py), one table per grid, and
says on the message bar what its OK wrote or its Cancel put back. Move to grid
and Set destagger… write through the session (session.py's `move_lines`, and
`set_travel_shift` in session_parts/line_corrections.py) and say what
happened. The menus that ask for all three are in ui/survey_dock.py.

Its slots guard their bodies, and its Edit lines tables are modeless, as
plugin.py's module docstring explains; "the module docstring" in the comments
below means that one.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from nsgeo.project import ProjectError
from qgis.core import Qgis
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialog, QInputDialog

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.edit_lines_dialog import EditLinesDialog


class LineEditsFlow:
    """Opens Edit lines… tables, and moves lines or sets their destagger, for Survey."""

    def __init__(self, session: SiteSession, iface: Any, reporter: Reporter) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self._reporter = reporter
        #: The open Edit lines tables, one per grid id; `unload` closes them.
        self.edit_lines_dialogs: dict[str, EditLinesDialog] = {}

    def dispose(self) -> None:
        """Drop the session, where `unload` drops the plugin's."""
        self.session = None

    def open_edit_lines_dialog(self, grid_id: str, keys: Sequence[str] = ()) -> None:
        # A slot of the Survey panel's edit_lines_requested: guarded, so a
        # failure reaches the message bar and never the swallowing signal.
        try:
            self._open_edit_lines_dialog(grid_id, keys)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not open Edit lines: {exc}", Qgis.MessageLevel.Critical)

    def _open_edit_lines_dialog(self, grid_id: str, keys: Sequence[str] = ()) -> None:
        # Modeless, one table per grid -- AddDataFlow.open_add_data_dialog()'s shape: a
        # second request for the same grid raises the open table and selects
        # the lines asked for (line editing spec §4.1).
        assert self.session is not None
        if not self.session.is_open:
            return
        existing = self.edit_lines_dialogs.get(grid_id)
        if existing is not None and existing.opened_against != self.session.json_path:
            # Tables are keyed by grid id, and "A" or "Grid1" recur from site
            # to site: a table opened against the old site would only be
            # refused at OK and lose its edits (line editing spec §3 call 14).
            # reject() runs `finished`, which drops it from the dict.
            existing.reject()
            existing = self.edit_lines_dialogs.get(grid_id)
        if existing is not None:
            existing.select_keys(keys)
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        dialog = EditLinesDialog(self.session, grid_id, select=keys, parent=self.iface.mainWindow())

        def finished(result: int) -> None:
            # A pyqtSignal slot: must not raise (module docstring). The write
            # was done, and re-checked, by EditLinesDialog.accept().
            try:
                if result == QDialog.DialogCode.Accepted and dialog.outcome is not None:
                    self._reporter.message(
                        f"Edit lines · {grid_id}: {dialog.outcome.message()}",
                        Qgis.MessageLevel.Warning
                        if dialog.outcome.skipped
                        else Qgis.MessageLevel.Info,
                    )
                elif dialog.put_back_error:
                    self._reporter.message(
                        f"Edit lines · {grid_id}: could not put the lines back "
                        f"({dialog.put_back_error}); what Apply wrote stays.",
                        Qgis.MessageLevel.Warning,
                    )
                elif dialog.put_back_outcome is not None:
                    self._reporter.message(
                        f"Edit lines · {grid_id}: {dialog.put_back_outcome.put_back_message()}",
                        Qgis.MessageLevel.Warning
                        if dialog.put_back_outcome.skipped
                        else Qgis.MessageLevel.Info,
                    )
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                self._reporter.message(
                    f"Edit lines · {grid_id}: could not report the edit: {exc}",
                    Qgis.MessageLevel.Warning,
                )
            finally:
                dialog.deleteLater()
                if self.edit_lines_dialogs.get(grid_id) is dialog:
                    del self.edit_lines_dialogs[grid_id]

        def clear_if_current() -> None:
            # Identity only, never touching `dialog` (already gone).
            if self.edit_lines_dialogs.get(grid_id) is dialog:
                del self.edit_lines_dialogs[grid_id]

        dialog.finished.connect(finished)
        dialog.destroyed.connect(clear_if_current)
        self.edit_lines_dialogs[grid_id] = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def move_lines(self, keys: list[str], grid_id: str) -> None:
        """Move lines to another grid, from the Survey panel's Move to grid.

        A slot: it never raises, and reports on the message bar (line editing
        spec §3 call 7). Lines already on the grid are left alone."""
        try:
            assert self.session is not None
            outcome = self.session.move_lines(keys, grid_id)
        except (KeyError, ProjectError) as exc:
            # str(KeyError) is repr(arg): quotes inside the bar's own quotes.
            what = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
            self._reporter.message(f"Move to {grid_id}: {what}", Qgis.MessageLevel.Critical)
            return
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not move the lines: {exc}", Qgis.MessageLevel.Critical)
            return
        self._reporter.message(
            f"Move to {grid_id}: {outcome.message()}",
            Qgis.MessageLevel.Warning if outcome.skipped else Qgis.MessageLevel.Info,
        )

    def open_destagger_dialog(self, keys: list[str]) -> None:
        """Ask for one destagger and set it on every GPS line in `keys`
        (Survey panel, Set destagger…). A slot: it never raises, and reports on
        the message bar. The box starts at the lines' shared value, or at 0 when
        they differ."""
        try:
            assert self.session is not None
            shifts = {
                self.session.line_for_key(k).placement.travel_shift  # type: ignore[union-attr]
                for k in keys
                if self.session.is_gps_line(k)
            }
            start = shifts.pop() if len(shifts) == 1 else 0.0
            value, accepted = QInputDialog.getDouble(
                self.iface.mainWindow(),
                "Destagger",
                "Move every trace forward along the way its line was walked, "
                f"for {len(keys)} GPS line(s), by (m):",
                start,
                -2.0,
                2.0,
                2,
                Qt.WindowType(0),  # no flags: the step comes after them in the overload
                0.01,  # a wheel notch is 0.01 m, as in the import dialog's Destagger box
            )
            if not accepted:
                return
            self.session.line_corrections.set_travel_shift(keys, value)
        except (KeyError, ValueError) as exc:
            what = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
            self._reporter.message(
                f"could not set the destagger: {what}", Qgis.MessageLevel.Critical
            )
            return
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not set the destagger: {exc}", Qgis.MessageLevel.Critical
            )
            return
        self._reporter.message(f"destagger set to {value:+.2f} m on {len(keys)} GPS line(s)")
