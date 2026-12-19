"""Set velocity… for a grid, Set velocity override… for a line, and Set velocity for N lines….

Holds `VelocityFlow`, which `NsgeoPlugin.initGui` builds once the Profile
panel exists, and connects the Survey panel's `grid_velocity_requested`,
`line_velocity_requested` and `bulk_velocity_requested` to. A grid's or a
line's request opens the modeless `VelocityDialog` (ui/velocity_dialog.py),
one at a time; while it is open the fit selected in it is shown on the
profile (ui/fit_review.py, `FitReview`) and the rest of QGIS is blocked
(ui/input_gate.py, `InputGate`). Set velocity for N lines… asks for one
number and sets it on every line. The answers are written through the
session (session.py's `apply_grid_velocity`, and
session_parts/line_velocity.py's `apply_line_velocity` and
`set_lines_velocity`). The menus that ask for all three are in
ui/survey_dock.py.

Its slots guard their bodies, and its dialog is modeless, as plugin.py's
module docstring explains; "the module docstring" in the comments below
means that one.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from nsgeo.project import ProjectError
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_display import VELOCITY_DECIMALS, velocity_number
from qgis.core import Qgis
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialog, QInputDialog

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.fit_review import FitReview
from nsgeo_qgis.ui.input_gate import InputGate
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.velocity_dialog import VelocityDialog


class VelocityFlow:
    """Opens the velocity dialogs Survey asks for, and writes what they answer."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        profile_dock: ProfileDock,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.profile_dock: ProfileDock | None = profile_dock
        self._reporter = reporter
        #: The open Set velocity… / Set velocity override… dialog (#185).
        self.velocity_dialog: VelocityDialog | None = None

    def dispose(self) -> None:
        """Drop the Profile panel and the session, where `unload` drops the Profile panel."""
        self.profile_dock = None
        self.session = None

    def open_bulk_velocity_dialog(self, keys: list[str]) -> None:
        """Ask for one velocity and set it as the override of every line in `keys`
        (Survey panel, Set velocity for N lines…). OK is the confirmation. A slot:
        it never raises, and reports on the message bar. The box starts at the lines'
        shared override, else at the velocity the first line resolves to. A velocity
        from a line's saved fits is replaced (the fits stay), and the label says so."""
        try:
            assert self.session is not None
            session = self.session
            models = {session.line_for_key(k).velocity for k in keys}
            start_model = (
                models.pop()
                if len(models) == 1 and None not in models
                else session.resolved_velocity(keys[0])
            )
            n_src = sum(1 for k in keys if session.line_for_key(k).velocity_source is not None)
            label = [f"Velocity for {len(keys)} line{'s' if len(keys) != 1 else ''} (m/ns):"]
            if n_src:
                label.append(
                    f"{n_src} of these lines "
                    + ("has" if n_src == 1 else "have")
                    + " a velocity from "
                    + ("its" if n_src == 1 else "their")
                    + " saved fits; it will be replaced. The fits stay saved on the lines."
                )
            label.append("Migration steps keep their own velocity.")
            value, accepted = QInputDialog.getDouble(
                self.iface.mainWindow(),
                "Velocity",
                "\n".join(label),
                start_model.surface_velocity,
                0.0,
                0.3,
                VELOCITY_DECIMALS,
                Qt.WindowType(0),  # no flags: the step comes after them in the overload
                0.001,
            )
            if not accepted:
                return
            session.line_velocity.set_lines_velocity(keys, VelocityModel.constant(value))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            what = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
            self._reporter.message(
                f"could not set the velocity: {what}", Qgis.MessageLevel.Critical
            )
            return
        plural = "s" if len(keys) != 1 else ""
        self._reporter.message(
            f"velocity {velocity_number(value)} m/ns set on {len(keys)} line{plural}"
        )

    def open_velocity_dialog(self, key: str) -> None:
        """Set or clear the line's velocity override, from a typed number or a
        saved fit. The answer is applied the moment it closes; while it is open
        only the Profile panel's pan and zoom work (`_run_velocity_dialog`).

        The line's velocity source says which fits produced the override, so
        every route here keeps it true (grid velocity spec §7.2): applying a
        fit or an average records them, a typed number drops the record, and
        clearing the override clears both."""
        try:
            dialog = VelocityDialog(self.session, key, parent=self.iface.mainWindow())
        except (KeyError, ProjectError) as exc:
            # The key was captured when a context menu was built; the line
            # may be gone by now.
            self._reporter.message(str(exc), Qgis.MessageLevel.Critical)
            return
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            # e.g. ValueError from a header with a non-positive epsr, which
            # loads fine and fails when its velocity is resolved.
            self._reporter.message(
                f"could not open the velocity dialog: {exc}", Qgis.MessageLevel.Critical
            )
            return
        self._run_velocity_dialog(
            dialog,
            lambda: self.session.line_velocity.apply_line_velocity(
                key, dialog.velocity(), dialog.chosen_source()
            ),
        )

    def open_grid_velocity_dialog(self, grid_id: str) -> None:
        """Set or clear a grid's velocity, from a typed number, one fit on its
        lines, or the average of the fits ticked (grid velocity spec §4). The
        Survey panel's grid Set velocity... opens this; Edit grid stays on its
        own menu item. Opened as the line's dialog is (`_run_velocity_dialog`).

        The grid's velocity source records the fits behind the number, as
        `open_velocity_dialog` does for a line. Line overrides are left alone."""
        try:
            dialog = VelocityDialog(self.session, grid_id=grid_id, parent=self.iface.mainWindow())
        except (KeyError, ProjectError) as exc:
            # The id was captured when a context menu was built; the grid may
            # be gone by now.
            self._reporter.message(str(exc), Qgis.MessageLevel.Critical)
            return
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not open the velocity dialog: {exc}", Qgis.MessageLevel.Critical
            )
            return
        self._run_velocity_dialog(
            dialog,
            lambda: self.session.apply_grid_velocity(
                grid_id, dialog.velocity(), dialog.chosen_source()
            ),
        )

    def _run_velocity_dialog(self, dialog: VelocityDialog, apply: Callable[[], None]) -> None:
        """Show a velocity dialog, `apply` its answer if accepted, and dispose
        of it. While it is open the selected fit is shown on the profile
        (`FitReview`, #185): its line, as a preview when it is not the working
        line, with the fit's curve lit and the view framed on it. Closing the
        dialog, however it closes, puts the working line back as it was.

        Modeless, as every dialog here (the module docstring's modal-dialog
        note), so that the Profile panel can still pan and zoom: an `exec()`
        would block its input with the rest of QGIS. The rest of QGIS stays
        blocked all the same (`InputGate`), and the panel's view takes no
        gesture but pan and zoom (`ProfileDock.begin_review`), so no line is
        opened, picked, traced or trimmed until the dialog closes. Only one at
        a time: another request raises the open one. The site closing cancels
        it."""
        if self.velocity_dialog is not None:
            dialog.deleteLater()
            self.velocity_dialog.raise_()
            self.velocity_dialog.activateWindow()
            return
        dock = self.profile_dock
        review = FitReview(self.session, dock)
        gate = InputGate(
            dialog, dock.navigation_widgets() if dock is not None else [], self.iface.mainWindow()
        )

        def finished(result: int) -> None:
            try:
                gate.remove()
                with contextlib.suppress(TypeError, RuntimeError):
                    self.session.site_closed.disconnect(dialog.reject)
                if result == QDialog.DialogCode.Accepted:
                    review.close()  # before the velocity changes what the working line shows
                    apply()
            except Exception as exc:  # noqa: BLE001 -- a slot on finished
                self._reporter.message(
                    f"could not set the velocity: {exc}", Qgis.MessageLevel.Critical
                )
            finally:
                review.close()
                review.deleteLater()
                dialog.deleteLater()
                if self.velocity_dialog is dialog:
                    self.velocity_dialog = None

        def clear_if_current() -> None:
            # As LineChoiceFlow.open_line_choice_dialog's: compare identity only.
            if self.velocity_dialog is dialog:
                self.velocity_dialog = None

        try:
            dialog.fit_highlighted.connect(review.show)
            dialog.finished.connect(finished)
            dialog.destroyed.connect(clear_if_current)
            # The gate blocks every way to close the site from QGIS's own
            # windows, but not a native menu bar (macOS): a site closed under
            # the dialog cancels it.
            self.session.site_closed.connect(dialog.reject)
            self.velocity_dialog = dialog
            review.show(dialog.highlighted_ref(), at_once=True)
            gate.install()
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not open the velocity dialog: {exc}", Qgis.MessageLevel.Critical
            )
            gate.remove()
            review.close()
            review.deleteLater()
            dialog.deleteLater()
            self.velocity_dialog = None
