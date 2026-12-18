"""The Profile panel's gain strip, kept on the curve step selected in Processing.

Holds `GainCurveLink`, which `NsgeoPlugin.initGui` builds once the Profile
and Processing panels exist and connects Processing's `step_selected`,
the session's `line_loaded` and the strip's drags and Reset to. When the
selected step has a curve (`gain_curve`), it shows the strip on that
curve, on the step's own clock, or hides it; a drag or Reset writes the
new curve back to that step in the session. The strip widget and the
invariants its owner token keeps are ui/gain_strip.py; the panels are
ui/profile_dock.py and ui/processing_dock.py.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one, except where
it names `mouseMoveEvent`'s buttons() check, which is ui/gain_strip.py's.
"""

from __future__ import annotations

from typing import Any

from nsgeo.processing import build_step, retime_ns
from qgis.core import Qgis
from qgis.PyQt.QtWidgets import QMessageBox

from nsgeo_qgis import step_inputs
from nsgeo_qgis.lookup import identity_curve
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.processing_dock import ProcessingDock
from nsgeo_qgis.ui.profile_dock import ProfileDock, curve_param_name

RESET_TITLE = "Reset gain curve"
RESET_QUESTION = "Reset the gain curve to a flat 0 dB? Its {n} points will be lost."


class GainCurveLink:
    """Shows the selected curve step on the gain strip, and writes the strip's edits back."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        processing_dock: ProcessingDock,
        profile_dock: ProfileDock,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.processing_dock: ProcessingDock | None = processing_dock
        self.profile_dock: ProfileDock | None = profile_dock
        self._reporter = reporter
        # What the gain strip was last given, kept in lockstep with what it
        # actually displays -- the same shape ProcessingDock keeps
        # `_shown`/`_shown_step` in for the parameter form. `_gain_owner`
        # is the opaque token the strip compares (see `sync_gain_strip`
        # for why it is (key, row, generation) and not the step itself);
        # `_gain_step` is the exact object a write must still find at that
        # row (see `on_gain_points`).
        self._gain_owner: tuple[str, int, int] | None = None
        self._gain_step: Any = None
        self._gain_generation = 0

    def dispose(self) -> None:
        """Forget the strip's curve and drop the panels and the session,
        where `unload` drops the Profile panel."""
        # The strip's owner token and step go with the dock they described.
        self._gain_owner = None
        self._gain_step = None
        self.profile_dock = None
        self.processing_dock = None
        self.session = None

    @staticmethod
    def _curve_param_name(step: Any) -> str | None:
        """The name of a step's curve-kind parameter, if it has one. Decided
        by the schema's kind, never by the step's name."""
        return curve_param_name(step)

    def sync_gain_strip(self, row: int) -> None:
        # Slots on session/dock signals can still fire after unload() nulls
        # these -- the docks are only deleteLater()'d, not disconnected, so
        # a still-queued signal can reach here before the C++ side is
        # actually gone. An AssertionError here would die silently (see the
        # module docstring); None-guard the same way _update_enabled does.
        if self.session is None or self.profile_dock is None:
            return
        try:
            key = self.session.current_key
            if key is None or row < 0:
                self.profile_dock.show_gain_strip(None)
                return
            entries = self.session.stack_for(key).entries
            if row >= len(entries):
                self.profile_dock.show_gain_strip(None)
                return
            step = entries[row][0]
            name = self._curve_param_name(step)
            if name is None:
                self.profile_dock.show_gain_strip(None)
                return
            stack = self.session.stack_for(key)
            if self._refusal_above(row):
                # A step above the curve refuses, so the curve's input clock
                # is unknown (the zero falls back to 0.0): a strip drawn now
                # would draw and write on the wrong clock. Shown again once
                # the refusal is fixed (the rebuild re-selects the row).
                # Decided from the panel's note, no stack evaluation.
                self.profile_dock.show_gain_strip(None)
                return
            if step_inputs.clock_unknown(stack, row):
                # The step's clock is not known yet (samples still loading
                # behind an enabled Time zero): a strip drawn now would sit on
                # the wrong clock. `resync_gain_strip` shows it on
                # `line_loaded`. Decided without evaluating the stack: this
                # runs on every drag echo, and evaluating a refusing stack
                # logs a warning each time.
                self.profile_dock.show_gain_strip(None)
                return
            # The owner token the strip compares against the one already on
            # screen, so it can end a gesture that belongs to a curve no
            # longer displayed (see the gain strip module docstring's fourth
            # invariant). It cannot simply be the step object: every move of a
            # drag replaces the step, so the token has to stay stable across
            # this strip's *own* edits or the very first move would end its
            # own gesture. It cannot be (key, row) alone either: a stack
            # mutation that swaps a different step into the same row leaves
            # that pair unchanged, and the payload would then be refused
            # mid-drag while the write target had already moved -- exactly the
            # failure this fixes, one row along. So: (key, row) plus a
            # generation bumped whenever a genuinely different step object
            # arrives. `on_gain_points` records the object it is about to
            # write *before* writing it, which is what keeps a drag's own echo
            # from reading as a different step here.
            if step is not self._gain_step:
                self._gain_generation += 1
            self._gain_owner, self._gain_step = (key, row, self._gain_generation), step
            self.profile_dock.show_gain_strip(
                step.params[name], self._gain_owner, self.profile_dock.step_input_zero_ns(row)
            )
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            self._reporter.message(
                f"could not show the gain curve: {exc}", Qgis.MessageLevel.Warning
            )

    def _refusal_above(self, row: int) -> bool:
        """True when the Processing panel notes a refusal at a row above
        `row` (so the step at `row` has no known input clock)."""
        refusal = self.processing_dock.refusal() if self.processing_dock is not None else None
        return refusal is not None and refusal.index < row

    def resync_gain_strip(self, key: str) -> None:
        """Re-run `sync_gain_strip` once `key`'s profiles finish loading.
        See its own connection in `initGui` for why this is needed at all:
        `ProcessingDock` reacts to `line_loaded` only to re-show a form with a
        time field and an enabled Time zero above its row, built before the
        samples loaded (that field has no clock until then), not to re-check
        the gain strip, so nothing else re-checks a strip `sync_gain_strip`
        last left hidden for want of an axis that has since arrived."""
        if self.session is None or self.processing_dock is None:
            return
        if key != self.session.current_key:
            return
        try:
            self.sync_gain_strip(self.processing_dock.current_row())
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            self._reporter.message(
                f"could not show the gain curve: {exc}", Qgis.MessageLevel.Warning
            )

    @staticmethod
    def _points_on_clock(points: list, from_zero_ns: float, to_zero_ns: float) -> list:
        """`[time_ns, gain_db]` points with the times moved between clocks."""
        return [[float(retime_ns(float(t), from_zero_ns, to_zero_ns)), float(g)] for t, g in points]

    def _replace_gain_step(self, key: str, row: int, old: Any, new: Any) -> None:
        """`session.replace_step`, putting `_gain_step` back to `old` if it
        raises: otherwise the identity barrier would refuse every later gain
        write against a step that never reached the stack."""
        try:
            self.session.replace_step(key, row, new)
        except Exception:
            if self._gain_step is new:
                self._gain_step = old
            raise

    def on_gain_points(self, points: list) -> None:
        if self.session is None or self.processing_dock is None:
            return
        try:
            key = self.session.current_key
            row = self.processing_dock.current_row()
            if key is None or row < 0:
                return
            step = self.session.stack_for(key).entries[row][0]
            # The second barrier against writing one curve onto another. The
            # first is the strip's own owner check, which ends a gesture whose
            # curve has left the screen; this one refuses the write itself
            # unless the selected row still holds the very step object
            # `sync_gain_strip` built the strip from. Identity, not name: two
            # `gain_curve` steps in one stack share a name and are not the
            # same step. Kept even though the first barrier should make it
            # unreachable, for the reason the module docstring gives for
            # `mouseMoveEvent`'s buttons() check -- this failure is silent
            # (no error, no log, no undo, and the strip goes on displaying the
            # curve it did not write), and a silent one is worth two barriers.
            # It is also the only barrier that covers `points_changed` being a
            # public signal on a public widget: an emit that never came from a
            # gesture at all never passes through the strip's owner check.
            if step is not self._gain_step:
                return
            name = self._curve_param_name(step)
            if name is None:
                return
            shown, input_zero = (
                self.profile_dock.shown_zero_ns(),
                self.profile_dock.step_input_zero_ns(row),
            )
            try:
                # Compared on the shown clock: an unmoved handle writes nothing.
                if [[float(a), float(b)] for a, b in points] == self._points_on_clock(
                    step.params[name], input_zero, shown
                ):
                    return
                params = dict(step.params)
                params[name] = self._points_on_clock(points, shown, input_zero)
            except (TypeError, ValueError) as exc:
                self._reporter.message(f"bad gain curve points: {exc}", Qgis.MessageLevel.Warning)
                return
            if step.params == params:
                # No actual change -- e.g. a plain click on a handle with no
                # movement, which GainStrip.mouseReleaseEvent still emits
                # unconditionally. Matches ProcessingDock._on_form_committed's
                # own no-op guard: a replace_step here would still dirty the
                # session and earn the user a save prompt for an edit they
                # never made.
                return
            try:
                new = build_step(step.name, **params)
            except ValueError as exc:
                self._reporter.message(str(exc), Qgis.MessageLevel.Warning)
                # Snap the strip back to the step's own curve: it still shows
                # the refused one (#49).
                self.profile_dock.show_gain_strip(
                    step.params[name], self._gain_owner, self.profile_dock.step_input_zero_ns(row)
                )
                return
            # Recorded before replace_step, exactly as
            # ProcessingDock._on_form_committed records `_shown_step`: the
            # stack_changed -> rebuild() -> step_selected echo this triggers
            # runs synchronously and reports this very object back to
            # sync_gain_strip, which must recognise it as the curve already
            # on screen rather than bump the generation and end the drag that
            # is still in progress.
            self._gain_step = new
            self._replace_gain_step(key, row, step, new)
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            self._reporter.message(
                f"could not change the gain curve: {exc}", Qgis.MessageLevel.Warning
            )

    def on_gain_reset(self) -> None:
        """The strip's Reset: the step's curve becomes a flat 0 dB across its
        input axis, after asking when that would lose a non-zero point."""
        if self.session is None or self.processing_dock is None:
            return
        try:
            key = self.session.current_key
            row = self.processing_dock.current_row()
            if key is None or row < 0:
                return
            if self._refusal_above(row):  # the strip is hidden on a refusal above
                return
            step = self.session.stack_for(key).entries[row][0]
            if step is not self._gain_step:  # same barrier as on_gain_points
                return
            name = self._curve_param_name(step)
            if name is None:
                return
            axis = self.processing_dock.input_axis(row)
            if axis is None:
                return
            flat = identity_curve(*axis)
            current = step.params[name]
            if [[float(t), float(g)] for t, g in current] == flat:
                return
            if any(float(g) != 0.0 for _t, g in current):
                answer = QMessageBox.question(
                    self.iface.mainWindow(),
                    RESET_TITLE,
                    RESET_QUESTION.format(n=len(current)),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            params = dict(step.params)
            params[name] = flat
            new = build_step(step.name, **params)
            # Recorded before replace_step, as on_gain_points does: the echo
            # must read as the curve already on screen.
            self._gain_step = new
            self._replace_gain_step(key, row, step, new)
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            self._reporter.message(
                f"could not reset the gain curve: {exc}", Qgis.MessageLevel.Warning
            )
