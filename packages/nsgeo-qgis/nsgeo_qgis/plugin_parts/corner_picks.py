"""Picking a grid dialog's corners, or its polygon, on the map.

Holds `CornerPicks`, which `NsgeoPlugin.initGui` builds before the toolbar,
beside `MapInstruction`, and `finish_with_pick_tool`. The grid dialog's Pick
buttons reach it: grid_dialog_flow.py's `open_grid_dialog()` connects each dialog's
`pick_requested`, `pick_all_requested` and `pick_polygon_requested` to
`start_pick` and `start_pick_polygon`. A pick hides the dialog, hands the
canvas a fresh `PickPointTool` (maptools/pick_tool.py), names what to click
through map_instruction.py, fills the dialog from each click
(ui/grid_dialog.py's `set_corner` and `set_polygon_feature`), and shows the
dialog again when it ends. The dialog's own `finished`, back in grid_dialog_flow.py,
releases a pick still running with `finish_with_pick_tool`.

Its slots guard their bodies, and the grid dialog is modeless, as plugin.py's
module docstring explains; "the module docstring" in the comments below means
that one, and open_grid_dialog() is grid_dialog_flow.py's.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from qgis.core import Qgis, QgsPointXY
from qgis.PyQt import sip

from nsgeo_qgis.lookup import CORNER_ROLES
from nsgeo_qgis.maptools.pick_tool import PickPointTool
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.map_instruction import MapInstruction
from nsgeo_qgis.ui.grid_dialog import GridDialog


def finish_with_pick_tool(tool: PickPointTool) -> None:
    """Release a PickPointTool nobody will use again.

    Final review, I4 (found on the two-click grid tool this one replaced):
    `unsetMapTool()` -- all any finaliser used to do -- frees neither the
    tool nor the canvas items it put in the canvas's `QGraphicsScene` (that
    tool's `QgsRubberBand` then, the snap marker now), so every pick would
    leave one more of each behind for the life of the QGIS session.
    `dispose()` takes the items back (see its docstring for why that cannot
    live in `deactivate()`); `deleteLater()` covers the tool itself, which
    `QgsMapTool` parents to the canvas.

    Idempotent and safe to call from any finaliser -- a pick's own ending
    (`_arm_pick`'s `end`) or the dialog's `finished` -- including more than
    once for the same tool: `dispose()` is idempotent on its own, and the
    `sip.isdeleted` guard is what makes a second `deleteLater()` on an
    already-destroyed C++ object a no-op rather than a RuntimeError out of
    a signal slot.

    Deliberately does not touch the canvas: `cancelled` is emitted from
    inside `deactivate()`, i.e. while the canvas is part-way through
    switching tools, so calling `unsetMapTool()` from there would
    re-enter it. Each caller unsets the tool itself, where that is the
    right thing to do.
    """
    if sip.isdeleted(tool):
        return
    tool.dispose()
    tool.deleteLater()


class CornerPicks:
    """A grid dialog's map picks: one corner, Pick all's walk over the corners, or a polygon."""

    def __init__(self, iface: Any, map_instruction: MapInstruction, reporter: Reporter) -> None:
        self.iface = iface
        self.map_instruction = map_instruction
        self._reporter = reporter

    # ---- picking on the map (#63, spec §4.7) -------------------------------
    def start_pick(self, dialog: GridDialog, rows: list[int]) -> None:
        """Pick corners on the map: one row, or Pick all's walk over `rows`.

        The dialog hides while the canvas is clicked, and the message bar
        names the corner to click (C3). Each click fills the current row
        through `set_corner`, converting from the canvas CRS. A single
        pick's right-click cancels it; Pick all's skips the corner and
        leaves its row as it was, and Esc stops it, keeping what was
        picked. A conversion `set_corner` refuses ends the pick too: the
        dialog comes back with the reason in its status line. Picks never
        fit (C1).
        """
        armed: Callable[[], None] | None = None
        try:
            canvas = self.iface.mapCanvas()
            tool = PickPointTool(canvas)
            queue = list(rows)

            def prompt() -> str:
                role = CORNER_ROLES[queue[0]]
                if len(rows) == 1:
                    return f"Click the {role} corner. Right-click or Esc cancels."
                k = len(rows) - len(queue) + 1
                return (
                    f"Pick corners: click the {role} corner ({k} of {len(rows)}). "
                    "Right-click skips it, Esc stops."
                )

            end = armed = self._arm_pick(dialog, tool, prompt())

            def next_corner() -> None:
                queue.pop(0)
                if queue:
                    self.map_instruction.say_pick(prompt())
                else:
                    end()

            def picked(point: QgsPointXY, label: str) -> None:
                # A slot on tool.picked: guarded, and a failure ends the pick.
                try:
                    crs = canvas.mapSettings().destinationCrs()
                    if dialog.set_corner(queue[0], point, crs, label):
                        next_corner()
                    else:
                        end()  # set_corner wrote the reason in the status line
                except Exception as exc:  # noqa: BLE001 -- a slot: see the module docstring
                    self._reporter.message(
                        f"could not use the picked point: {exc}", Qgis.MessageLevel.Critical
                    )
                    end()

            def skipped() -> None:
                # A slot on tool.skipped (a right-click): guarded, as above.
                # Pick all moves on; a single pick has no next corner, so
                # skipping its one corner is its cancel.
                try:
                    next_corner()
                except Exception as exc:  # noqa: BLE001 -- a slot: see the module docstring
                    self._reporter.message(
                        f"could not skip the corner: {exc}", Qgis.MessageLevel.Critical
                    )
                    end()

            tool.picked.connect(picked)
            tool.skipped.connect(skipped)
        except Exception as exc:  # noqa: BLE001 -- a slot: see the module docstring
            self._reporter.message(f"could not start picking: {exc}", Qgis.MessageLevel.Critical)
            if armed is not None:
                armed()

    def start_pick_polygon(self, dialog: GridDialog) -> None:
        """Pick the polygon to fill the corners from (C5, #28): one click
        chooses the topmost polygon feature under it in the dialog's layer
        and feature lists. Right-click or Esc cancels."""
        armed: Callable[[], None] | None = None
        try:
            tool = PickPointTool(self.iface.mapCanvas(), mode="polygon")
            text = "Click the polygon to use. Right-click or Esc cancels."
            end = armed = self._arm_pick(dialog, tool, text)

            def polygon_picked(layer: Any, fid: int) -> None:
                # A slot on tool.polygon_picked: guarded, and the pick ends
                # however it went. A layer the dialog's list refuses is
                # reported in its status line by set_polygon_feature.
                try:
                    dialog.set_polygon_feature(layer, fid)
                except Exception as exc:  # noqa: BLE001 -- a slot: see the module docstring
                    self._reporter.message(
                        f"could not choose the picked polygon: {exc}", Qgis.MessageLevel.Critical
                    )
                finally:
                    end()

            tool.polygon_picked.connect(polygon_picked)
            tool.skipped.connect(lambda: end())
        except Exception as exc:  # noqa: BLE001 -- a slot: see the module docstring
            self._reporter.message(f"could not start picking: {exc}", Qgis.MessageLevel.Critical)
            if armed is not None:
                armed()

    def _arm_pick(self, dialog: GridDialog, tool: PickPointTool, text: str) -> Callable[[], None]:
        """Hand the canvas to `tool` for `dialog`, and return the pick's `end`.

        Hides the dialog (C3 -- possible only because it is modeless: see
        open_grid_dialog()), sets the tool and says `text` in the message
        bar. `end()` is the one way a pick finishes, however it finishes --
        the last corner, a right-click, Esc, a switch to another map tool,
        an exception -- and each of those is wired to it here or by the
        caller. It finishes and unsets the tool, releases it and its canvas
        items, pops the message and shows the dialog again; the dialog
        comes back even if a step before it failed. Calling it twice is
        harmless.

        The one finisher that does not come through here is the dialog's
        own `finished` (closed mid-pick): see open_grid_dialog().
        """
        canvas = self.iface.mapCanvas()
        ended = False

        def end(unset: bool = True) -> None:
            nonlocal ended
            if ended:
                return
            ended = True
            try:
                try:
                    tool.finish()
                    if unset and canvas.mapTool() is tool:
                        canvas.unsetMapTool(tool)
                finally:
                    self.map_instruction.pop_pick_message()
                    finish_with_pick_tool(tool)
            except Exception as exc:  # noqa: BLE001 -- reached from slots: see the module docstring
                self._reporter.message(
                    f"could not finish picking cleanly: {exc}", Qgis.MessageLevel.Warning
                )
            finally:
                if not sip.isdeleted(dialog):
                    dialog.show()
                    dialog.raise_()

        def cancelled() -> None:
            # Emitted from inside the tool's deactivate(), while the canvas
            # is part-way through switching to another tool: there is
            # nothing to unset, and unsetting would re-enter the switch.
            end(unset=False)

        def failed(reason: str) -> None:
            # The tool caught an exception in a method Qt called (see
            # pick_tool.py's module docstring): say so, and end the pick.
            self._reporter.message(
                f"picking on the map failed: {reason}", Qgis.MessageLevel.Critical
            )
            end()

        tool.cancelled.connect(cancelled)
        tool.stopped.connect(lambda: end())
        tool.failed.connect(failed)
        try:
            running = canvas.mapTool()
            if isinstance(running, PickPointTool):
                # A pick is already running: the dialog was re-shown mid-pick
                # (Add grid again) and a Pick pressed. That pick ends first,
                # through its own cancelled path, so its dialog.show() and
                # its message's removal happen before this one starts.
                canvas.unsetMapTool(running)
            # Modeless, so an ordinary hide: the canvas stays interactive
            # (round 4, Finding 1 -- this is what exec() could not survive).
            dialog.hide()
            canvas.setMapTool(tool)
            # Esc reaches the tool only through the canvas's key events.
            canvas.setFocus()
            self.map_instruction.say_pick(text)
        except Exception:
            end()
            raise
        return end
