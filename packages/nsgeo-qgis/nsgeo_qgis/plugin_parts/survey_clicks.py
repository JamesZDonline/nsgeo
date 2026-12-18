"""What a click in the Survey panel turns the Map and Processing panels to.

Holds `SurveyClicks`, which `NsgeoPlugin.initGui` builds once the Map panel
exists and connects the Survey panel's `mag_grid_selected`,
`gpr_item_clicked` and `section_clicked`, and the Mag page's `grid_chosen`,
to. A click on a mag grid turns the Map panel to its Magnetometer page at
that grid and shows the grid's steps in Processing; a click on a GPR grid,
line or cut turns it back to the GPR page and Processing back to the open
line; a section heading turns it to that section's page. The Map panel
itself is ui/map_dock.py, the Mag page ui/mag_dock.py, and the clicks come
from ui/survey_dock.py's `_on_item_clicked`.

Its slots guard their bodies, as plugin.py's module docstring explains.
"""

from __future__ import annotations

from qgis.core import Qgis

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.mag_dock import MagDock
from nsgeo_qgis.ui.map_dock import MapDock


class SurveyClicks:
    """Turns the Map and Processing panels to what was clicked in Survey."""

    def __init__(
        self, session: SiteSession, map_dock: MapDock, mag_dock: MagDock, reporter: Reporter
    ) -> None:
        self.session: SiteSession | None = session
        self.map_dock: MapDock | None = map_dock
        self.mag_dock: MagDock | None = mag_dock
        self._reporter = reporter

    def dispose(self) -> None:
        """Drop the panels and the session, where `unload` drops the panels."""
        self.map_dock = None
        self.mag_dock = None
        self.session = None

    def open_mag_grid(self, grid_id: str) -> None:
        """`mag_grid_selected` / `MagDock.grid_chosen`: the Processing panel shows the
        grid's steps. A slot: never raises."""
        try:
            if self.session is not None:
                self.session.mag.open_mag_grid(grid_id)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not show the grid's steps: {exc}", Qgis.MessageLevel.Warning
            )

    def mag_grid_clicked(self, grid_id: str) -> None:
        """`mag_grid_selected`: the Map panel turns to the Magnetometer page and
        takes the grid, open or closed, and is never opened or raised: a panel
        you closed stays closed until you bring it back (M22 walk C1). The click
        also shows the grid's steps in Processing (M19b walkthrough S2). A slot:
        never raises."""
        try:
            panel = self.map_dock
            if panel is None or self.mag_dock is None:
                return
            panel.set_instrument("mag")
            self.mag_dock.show_grid(grid_id)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not show the Map panel: {exc}", Qgis.MessageLevel.Warning
            )

    def gpr_item_clicked(self) -> None:
        """`gpr_item_clicked`: Processing goes back to the line open in Profile (or
        to nothing) rather than keep a mag grid's steps beside a GPR grid, and the
        Map panel turns to the GPR page, open or closed, never opened or raised, so
        it opens on what was clicked last (M22 walk C1). The two fail apart, each
        with its own message. A slot: never raises."""
        try:
            if self.session is not None:
                self.session.mag.leave_mag_grid()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not show the line's steps: {exc}", Qgis.MessageLevel.Warning
            )
        try:
            panel = self.map_dock
            if panel is not None:
                panel.set_instrument("gpr")
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not show the Map panel: {exc}", Qgis.MessageLevel.Warning
            )

    def section_clicked(self, instrument: str) -> None:
        """`section_clicked`: a Survey section row turns the Map panel to its
        instrument's page, open or closed, never opened or raised, as a grid click
        does (M22 PR 3 walk S2). Processing is left as it is. A slot: never raises."""
        try:
            panel = self.map_dock
            if panel is not None:
                panel.set_instrument(instrument)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not show the Map panel: {exc}", Qgis.MessageLevel.Warning
            )
