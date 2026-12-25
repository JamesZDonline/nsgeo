"""Add grid…, Edit grid… and Fit a grid to tracks: the grid dialog.

Holds `GridDialogFlow`, which `NsgeoPlugin.initGui` builds before the
toolbar and connects the toolbar's Add grid… and the Survey panel's add
grid, edit grid and Fit a grid to tracks requests to. It opens the modeless
`GridDialog` (ui/grid_dialog.py), one at a time, and its OK writes a new
grid into the session (moving the fitted lines into it), or an edited one
with its velocity and elevation setting kept right. The dialog's Pick buttons
are corner_picks.py's.
Add data's New GPR grid… and New mag grid… open the dialog through
`open_grid_dialog`, and New GPR grid… sets `owner`.

Its slots guard their bodies, and the grid dialog is modeless, as plugin.py's
module docstring explains; "the module docstring" in the comments below means
that one.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from typing import Any

from nsgeo.geometry import Grid, fit_frame, measure_spacing
from qgis.core import Qgis
from qgis.PyQt.QtWidgets import QDialog

from nsgeo_qgis.lookup import CORNER_TABLE_ORDER, SizeSuggestion
from nsgeo_qgis.maptools.pick_tool import PickPointTool
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.corner_picks import CornerPicks, finish_with_pick_tool
from nsgeo_qgis.plugin_parts.map_instruction import MapInstruction
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.add_data_dialog import AddDataDialog
from nsgeo_qgis.ui.grid_dialog import DEFAULT_SPACING, GridDialog


class GridDialogFlow:
    """The one grid dialog at a time: open it, and save what its OK gives."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        corner_picks: CornerPicks,
        map_instruction: MapInstruction,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.corner_picks = corner_picks
        self.map_instruction = map_instruction
        self._reporter = reporter
        #: The open grid dialog, if any; `unload` rejects it.
        self.grid_dialog: GridDialog | None = None
        # The Add data dialog whose New GPR grid… opened self.grid_dialog, so a
        # second click raises it instead of refusing. Cleared with grid_dialog.
        self.owner: AddDataDialog | None = None

    def dispose(self) -> None:
        """Drop the session, where `unload` drops the plugin's."""
        self.session = None

    def open_grid_dialog(
        self,
        grid_id: str | None,
        *,
        instrument: str = "gpr",
        proposed: Grid | None = None,
        move_keys: Sequence[str] = (),
        suggested: SizeSuggestion | None = None,
        lock_instrument: bool = False,
        on_added: Callable[[str], None] | None = None,
        on_closed: Callable[[], None] | None = None,
    ) -> None:
        # A slot of the toolbar's Add grid and the Survey panel's add and edit
        # grid requests: guarded, so a failure reaches the message bar and
        # never the swallowing signal (#15).
        try:
            self._open_grid_dialog(
                grid_id,
                instrument=instrument,
                proposed=proposed,
                move_keys=move_keys,
                suggested=suggested,
                lock_instrument=lock_instrument,
                on_added=on_added,
                on_closed=on_closed,
            )
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not open the grid dialog: {exc}", Qgis.MessageLevel.Critical
            )

    def _open_grid_dialog(
        self,
        grid_id: str | None,
        *,
        instrument: str,
        proposed: Grid | None,
        move_keys: Sequence[str],
        suggested: SizeSuggestion | None,
        lock_instrument: bool,
        on_added: Callable[[str], None] | None,
        on_closed: Callable[[], None] | None,
    ) -> None:
        # Fix round 4, Finding 1 (critical): GridDialog must be
        # modeless. QDialog.exec()'s application-modal event loop
        # terminates the instant the dialog is hidden -- verified
        # directly: a bare QDialog.exec() with a QTimer calling hide()
        # returns 0 in the same turn. CornerPicks.start_pick()'s dialog.hide()
        # (called from a slot that only fires *while* exec() would be
        # running) would therefore end the modal loop before the user
        # could click the canvas even once -- a map pick could never
        # actually work under a real event loop. show() instead of
        # exec() means the rest of this method's old post-exec() logic
        # (commit the result, release a still-active pick tool, dispose
        # the dialog) can no longer run synchronously
        # after a blocking call; it lives in finished() below instead,
        # which fires exactly once for accept, reject, or the window
        # closed any other way.
        assert self.session is not None
        if not self.session.is_open:
            return
        if self.grid_dialog is not None and (
            proposed is not None or move_keys or on_added is not None
        ):
            # Fit to these tracks while another grid dialog is open: showing the
            # open one would drop this request, and its OK could then move the
            # wrong lines. Refuse, and leave the open dialog's own request alone.
            # Show the open one too, so the user can see what to close.
            self._reporter.message("Close the open grid dialog first.", Qgis.MessageLevel.Warning)
            self.grid_dialog.show()
            self.grid_dialog.raise_()
            self.grid_dialog.activateWindow()
            return
        if self.grid_dialog is not None:
            # Modeless means the toolbar and dock stay clickable while
            # one is already open, unlike the old exec()'s
            # application-modal block. Only one at a time: a second
            # would fight the first over the canvas's one map tool
            # during a map pick.
            #
            # Fix round 5, Finding 5: show() too, not just raise_()/
            # activateWindow() -- CornerPicks.start_pick() hides the dialog
            # deliberately while a pick is in progress, and raising a
            # hidden window activates nothing visible. Without this,
            # re-triggering "Add grid" mid-pick was a silent no-op: no
            # window, no message.
            self.grid_dialog.show()
            self.grid_dialog.raise_()
            self.grid_dialog.activateWindow()
            return
        try:
            grid = self.session.grid(grid_id) if grid_id else None
        except KeyError as exc:
            # edit_grid_requested carries a grid id captured when a context
            # menu was built; it is stale if the grid was removed by then.
            # This is a QAction.triggered-style
            # slot (see the module docstring), so this must not raise.
            self._reporter.message(str(exc), Qgis.MessageLevel.Critical)
            return
        dialog = GridDialog(
            self.session,
            grid=grid,
            parent=self.iface.mainWindow(),
            canvas=self.iface.mapCanvas(),
            instrument=instrument,
            proposed=proposed,
            suggested=suggested,
            lock_instrument=lock_instrument,
        )
        # Fix round 5, Finding 2: modeless means the toolbar stays
        # clickable while the dialog is open, so the site it was opened
        # against can close or be replaced by a different one before OK
        # is clicked -- impossible under the old modal exec(), which
        # blocked the toolbar entirely. json_path identifies which site
        # session.site.grids/add_grid/replace_grid would actually act on.
        opened_against = self.session.json_path

        def finished(result: int) -> None:
            # `finished` is a slot on dialog.finished (a pyqtSignal): an
            # uncaught exception here would be swallowed by Qt (see the
            # module docstring), same hazard as everywhere else in this
            # file.
            try:
                if result == QDialog.DialogCode.Accepted:
                    if not self.session.is_open:
                        # session.add_grid/replace_grid would raise
                        # ProjectError ("no site is open") here, which
                        # is not in the except below and has no outer
                        # handler -- it would escape this slot to
                        # stderr with an empty message bar, and the
                        # dialog would still close as if the grid had
                        # been saved.
                        self._reporter.message(
                            f"no site is open; grid {dialog.id_edit.text().strip()!r} "
                            "was not saved",
                            Qgis.MessageLevel.Critical,
                        )
                    elif self.session.json_path != opened_against:
                        # A *different* site opened under the dialog --
                        # not caught by the ValueError/KeyError below at
                        # all, since it is session.grids that changed
                        # meaning, not this grid's id: it could define
                        # its own grid with the same id as the one this
                        # dialog was editing, which would otherwise be
                        # silently overwritten with this dialog's
                        # geometry with no error whatsoever.
                        self._reporter.message(
                            "a different site was opened while the grid dialog was "
                            f"open; grid {dialog.id_edit.text().strip()!r} was not saved",
                            Qgis.MessageLevel.Critical,
                        )
                    else:
                        new_grid = dialog.result_grid()
                        try:
                            if grid is None:
                                self.session.add_grid(new_grid)
                                if move_keys:
                                    self._moved_into(move_keys, new_grid.id)
                                if on_added is not None:
                                    on_added(new_grid.id)
                            else:
                                new_grid = self._edited_grid_velocity(dialog, new_grid)
                                # The dialog has no elevation control, so the
                                # grid's setting is the one it has NOW; the
                                # ground stays with its lines.
                                new_grid = dataclasses.replace(
                                    new_grid,
                                    elevation=self.session.grid(new_grid.id).elevation,
                                )
                                report = self.session.replace_grid(new_grid)
                                if report.message():
                                    self._reporter.message(
                                        report.message(),
                                        Qgis.MessageLevel.Warning
                                        if report.outside
                                        else Qgis.MessageLevel.Info,
                                    )
                        except (ValueError, KeyError) as exc:
                            self._reporter.message(str(exc), Qgis.MessageLevel.Critical)
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                self._reporter.message(
                    f"could not save the grid: {exc}", Qgis.MessageLevel.Critical
                )
            finally:
                try:
                    # Fix round 2, Finding 4 (still applies to a modeless
                    # dialog): finished() can fire while a map pick is still
                    # in progress -- the map tool active, with neither a
                    # click nor the tool's cancelled signal ever having fired
                    # to release it. Left alone, that tool would later call
                    # back into the pick's ending (a click, a switch to
                    # another tool) against a `dialog` about to be deleted,
                    # raising RuntimeError out of a signal-connected slot.
                    canvas = self.iface.mapCanvas()
                    tool = canvas.mapTool()
                    if isinstance(tool, PickPointTool):
                        # unsetMapTool() -> deactivate() -> cancelled -> the
                        # pick's end() would otherwise re-show `dialog` --
                        # already finished here, and about to be
                        # deleteLater()'d below regardless -- for one
                        # event-loop turn before its own deletion actually
                        # runs (round 3, Finding 3). blockSignals() lets
                        # deactivate()'s own cleanup (clearing the snap
                        # marker) run without re-triggering that.
                        tool.blockSignals(True)
                        canvas.unsetMapTool(tool)
                        # blockSignals() above is exactly why this cannot
                        # lean on the pick's own ending for the disposal or
                        # the message: those are suppressed here on purpose.
                        finish_with_pick_tool(tool)
                    self.map_instruction.pop_pick_message()
                except Exception as exc:  # noqa: BLE001 -- see the module docstring
                    self._reporter.message(
                        f"could not close the grid dialog cleanly: {exc}",
                        Qgis.MessageLevel.Warning,
                    )
                finally:
                    # Fix round 1, Finding 3: `dialog` is parented to the
                    # main window and nothing else ever deleted it, so
                    # every grid dialog opened stayed alive (with its full
                    # widget tree) for the life of the QGIS session --
                    # harmless for one dialog, but a segfault at
                    # interpreter shutdown once enough of them pile up
                    # alongside a QgsMapCanvas and the canvas items a map
                    # tool left in its scene (verified with gdb).
                    dialog.deleteLater()
                    self.grid_dialog = None
                    self.owner = None
                    run_on_closed()

        def run_on_closed() -> None:
            # Whoever asked for this dialog hears it is gone, after on_added.
            if on_closed is None:
                return
            try:
                on_closed()
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                self._reporter.message(
                    f"could not restore the window: {exc}", Qgis.MessageLevel.Warning
                )

        def clear_if_current() -> None:
            # Fix round 5, Finding 6: `finished` above is the only path
            # that is *expected* to clear self.grid_dialog, but if the
            # dialog were ever destroyed some other way (probed
            # directly: setParent(None) + deleteLater() bypasses
            # finished() entirely), the tracker would stay stale --
            # unload() would then call reject() on an already-deleted
            # C++ object (RuntimeError), and every later "Add grid"
            # would wedge forever calling show()/raise_() on it (Finding
            # 5's fix above). destroyed() fires from the QObject
            # destructor itself, after the C++ side is gone, so this
            # must not touch `dialog` at all -- only compare Python
            # object identity. The `is` check matters: by the time this
            # object is actually destroyed, self.grid_dialog may
            # already point to a newer dialog opened in between (this
            # one's own deleteLater() above is itself deferred), and
            # clearing unconditionally would wedge *that* one instead.
            if self.grid_dialog is dialog:
                self.grid_dialog = None
                self.owner = None
                run_on_closed()
            # The overlay's canvas item belongs to the canvas, not the
            # dialog, so a dialog destroyed without finished() must still
            # give it back (dispose() is idempotent). Held by a local
            # reference: `dialog` is already gone here.
            if overlay is not None:
                try:
                    overlay.dispose()
                except Exception as exc:  # noqa: BLE001 -- a slot on destroyed
                    self._reporter.message(
                        f"could not take the grid outline off the map: {exc}",
                        Qgis.MessageLevel.Warning,
                    )

        overlay = dialog.overlay
        dialog.finished.connect(finished)
        dialog.destroyed.connect(clear_if_current)
        dialog.pick_requested.connect(lambda row: self.corner_picks.start_pick(dialog, [row]))
        dialog.pick_all_requested.connect(
            lambda: self.corner_picks.start_pick(dialog, list(CORNER_TABLE_ORDER))
        )
        dialog.pick_polygon_requested.connect(lambda: self.corner_picks.start_pick_polygon(dialog))
        self.grid_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def fit_tracks(self, keys: list[str]) -> None:
        """Fit a grid to GPS tracks, from the Survey panel: Add grid… filled in
        with the fitted rectangle, and OK adds the grid and moves the lines
        into it. A slot: it never raises."""
        try:
            assert self.session is not None
            crs = self.session.site_crs()
            if not keys:
                return
            # Site order, so the first file leads whatever order they were picked in.
            order = {id(ln): i for i, ln in enumerate(self.session.site.lines)}
            lines = sorted(
                (self.session.line_for_key(k) for k in keys), key=lambda ln: order[id(ln)]
            )
            tracks = [ln.trace_coords({}) for ln in lines]
            if crs is None:
                self._reporter.message(
                    "Fit a grid: the site has no CRS yet", Qgis.MessageLevel.Critical
                )
                return
            spacing = measure_spacing(tracks) or DEFAULT_SPACING
            proposed = fit_frame(tracks, spacing).as_grid("_", crs, spacing)
            self.open_grid_dialog(None, proposed=proposed, move_keys=keys)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise into Qt
            self._reporter.message(
                f"could not fit a grid to the tracks: {exc}", Qgis.MessageLevel.Critical
            )

    def _moved_into(self, keys: Sequence[str], grid_id: str) -> None:
        """Move GPS lines into a grid just added and say so (Fit to these tracks)."""
        try:
            outcome = self.session.move_lines(keys, grid_id)
        except Exception as exc:  # noqa: BLE001 -- finished() is a slot: never raise
            self._reporter.message(
                f"grid {grid_id} was added, but the lines could not be moved into it: {exc}",
                Qgis.MessageLevel.Critical,
            )
            return
        text = f"moved {len(outcome.changed)} GPS line(s) into {grid_id}"
        for s in outcome.skipped:
            text += f"; {s.label} {s.reason}, so it was left as it is"
        self._reporter.message(
            text, Qgis.MessageLevel.Warning if outcome.skipped else Qgis.MessageLevel.Info
        )

    def _edited_grid_velocity(self, dialog: GridDialog, edited: Grid) -> Grid:
        """Edit grid's velocity at OK (grid velocity spec §7.2). The dialog is
        modeless and holds the grid as it opened, so its box is compared with
        the value it opened with. Unchanged: the grid's velocity and record as
        they are NOW, so a velocity set meanwhile (the grid velocity dialog,
        the strip's Apply to grid) is neither put back nor paired with the
        wrong record. Changed: the box's number, with no record."""
        if dialog.velocity_unchanged():
            now = self.session.grid(edited.id)
            return dataclasses.replace(
                edited, velocity=now.velocity, velocity_source=now.velocity_source
            )
        return dataclasses.replace(edited, velocity_source=None)
