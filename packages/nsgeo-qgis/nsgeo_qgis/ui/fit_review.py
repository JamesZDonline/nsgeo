"""Reviewing a velocity dialog's selected fit on the profile (#185).

A velocity dialog (a line's or a grid's) reports the fit selected in its table
on `fit_highlighted`. `FitReview` shows that fit's line in the Profile panel:
as a preview, through the session's own preview (the one map hover uses), when
it is not the working line. The line is never opened, so nothing about the
working line changes: its unsaved velocity points, its Processing panel, the
map selection.

Opening a line the first time reads and processes it, so a selection on
another line waits until it has stayed put for `REVIEW_SETTLE_MS`: holding an
arrow key shows only the row it stops on. A fit on the line already shown is
reviewed at once, and so is the one the dialog opens on.

`close()` ends the review as the dialog closes, however it closes: the preview
goes, and the Profile panel puts the working line's view back as it was.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from qgis.core import Qgis
from qgis.PyQt.QtCore import QObject, QTimer

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.velocity_fits import Ref

if TYPE_CHECKING:
    from nsgeo_qgis.ui.profile_dock import ProfileDock

# How long a selection on another line must stay put before that line is shown.
REVIEW_SETTLE_MS = 250


class FitReview(QObject):
    """One velocity dialog's review of its selected fits, for its life."""

    def __init__(
        self, session: SiteSession, dock: ProfileDock | None, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.dock = dock
        self._pending: Ref | None = None
        # The key this review put up as the preview, so `close` takes down
        # only its own.
        self._previewed: str | None = None
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REVIEW_SETTLE_MS)
        self._timer.timeout.connect(self._on_settled)
        if dock is not None:
            dock.begin_review()

    def show(self, ref: Ref | None, *, at_once: bool = False) -> None:
        """Review `ref` (line key, fit id), or stop lighting any fit for None.
        A slot on the dialog's `fit_highlighted`: it reports, never raises."""
        try:
            if self.dock is None or self._closed:
                return
            self._timer.stop()
            self._pending = None
            if ref is None:
                self.dock.highlight_saved_fit("", None)
                return
            key, fit_id = ref
            if at_once or key == self.dock.shown_key():
                self._review(key, fit_id)
                return
            # Unlights the last fit: it is not on the line about to be shown.
            self.dock.highlight_saved_fit(key, fit_id)
            self._pending = ref
            self._timer.start()
        except Exception as exc:  # noqa: BLE001 -- a slot must not raise into Qt
            _log(f"could not show the fit on the profile: {exc}", Qgis.MessageLevel.Critical)

    def close(self) -> None:
        """End the review: no pending switch, no preview of its own, and the
        working line's view back. Never raises: it runs in a `finally`."""
        try:
            self._timer.stop()
            self._pending = None
            if self.dock is None or self._closed:
                return
            self._closed = True
            if self._previewed is not None and self.session.preview_key == self._previewed:
                self.session.clear_preview()
            self._previewed = None
            self.dock.end_review()
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            _log(f"could not end the fit review: {exc}", Qgis.MessageLevel.Critical)

    def _on_settled(self) -> None:
        try:
            ref, self._pending = self._pending, None
            if ref is not None:
                self._review(*ref)
        except Exception as exc:  # noqa: BLE001 -- a slot must not raise into Qt
            _log(f"could not show the fit on the profile: {exc}", Qgis.MessageLevel.Critical)

    def _review(self, key: str, fit_id: str) -> None:
        """Show `key` (as a preview unless it is the working line) and review
        its fit there. A line or fit gone since the selection is skipped."""
        assert self.dock is not None
        if not self.session.is_open or key not in self.session.keys():  # noqa: SIM118 -- not a dict
            return
        fit = self.session.line_for_key(key).velocity_fits.get(fit_id)
        if fit is None:
            return
        if key == self.session.current_key:
            if self.session.preview_key is not None:
                self.session.clear_preview()
            self._previewed = None
        else:
            self.session.set_preview(key, int(fit.apex_trace))
            self._previewed = key
        self.dock.review_fit(key, fit_id)
