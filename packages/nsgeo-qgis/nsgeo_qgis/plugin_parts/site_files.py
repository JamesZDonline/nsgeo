"""New site…, Open site… and Save site: the toolbar's three file actions.

Holds `SiteFiles`, which `NsgeoPlugin.initGui` builds before the toolbar
and connects New site…, Open site… and Save site to. It asks to save a
changed site first (`save_with_prompt`, which `unload` also calls), shows
Find moved data files when an opened site's files have moved (#317), and
moves the map onto a site just opened, or onto a new site once its first
grid or GPS line arrives (#205). The survey itself is `SiteSession`
(session.py); where a site is on the map is site_zoom.py.

Its slots guard their bodies, and its dialog is modeless, as plugin.py's
module docstring explains; "the module docstring" in the comments below
means that one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nsgeo.project import MissingFilesError, ProjectError
from nsgeo.relocate import Relocator
from qgis.core import Qgis, QgsMessageLog, QgsProject
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SURVEY_FILE, SiteSession
from nsgeo_qgis.site_zoom import zoom_to_site
from nsgeo_qgis.ui.relocate_dialog import RelocateDialog


class SiteFiles:
    """The site's file actions, and moving the map onto a site just opened."""

    def __init__(self, session: SiteSession, iface: Any, reporter: Reporter) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self._reporter = reporter
        #: #205: True from an explicit New site or Open site... that had
        #: nothing to show, until the first grid or GPS line arrives; the map
        #: is moved onto the site then. A project read never sets it.
        self._zoom_pending = False
        #: The open Find moved data files dialog (#317), if any.
        self.relocate_dialog: RelocateDialog | None = None

    def dispose(self) -> None:
        """Drop the session, where `unload` drops the plugin's."""
        self.session = None

    def new_site(self) -> None:
        assert self.session is not None
        if self.session.dirty and not self.save_with_prompt(ask_first=True):
            return
        folder = QFileDialog.getExistingDirectory(
            self.iface.mainWindow(), "Choose an empty folder for the site"
        )
        if not folder:
            return
        try:
            self.session.new_site(Path(folder))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring:
            # new_site() only installs the site after a successful write
            # (ProjectError for a bad folder, but also a plain OSError for
            # e.g. a read-only filesystem), so the session is untouched
            # either way; this is the only chance to tell the user why
            # nothing happened.
            self._reporter.message(
                f"could not create the new site: {exc}", Qgis.MessageLevel.Critical
            )
            return
        self._zoom_pending = True  # nothing to show until a grid is added

    def open_site(self) -> None:
        assert self.session is not None
        if self.session.dirty and not self.save_with_prompt(ask_first=True):
            return
        path, _ = QFileDialog.getOpenFileName(
            self.iface.mainWindow(),
            "Open a survey file",
            "",
            f"nsgeo survey ({SURVEY_FILE});;All files (*)",
        )
        if not path:
            return
        try:
            self.session.open_site(Path(path))
        except MissingFilesError:
            # Files the site refers to have moved (#317): find them first.
            # Nothing was installed, so the open site (if any) stays as it is.
            self._find_moved_files(Path(path))
            return
        except Exception as exc:  # noqa: BLE001 -- see new_site() above; a
            # malformed survey file or an unreadable/corrupt referenced radar
            # file can raise ProjectError, RadarFileError (a DZT's, or a DT1
            # missing its .HD), or a plain OSError, none of
            # which install a session (open_site() only installs after
            # load_site() fully succeeds).
            self._reporter.message(f"could not open {path}: {exc}", Qgis.MessageLevel.Critical)
            return
        self._after_open()

    def _find_moved_files(self, json_path: Path) -> None:
        """Show Find moved data files for the site at `json_path` (#317).
        Modeless and single-instance, as `open_grid_dialog` is: Open in it
        opens the site with the found paths, Cancel changes nothing. Reached
        from Open site..., a slot, so it reports rather than raises."""
        if self.relocate_dialog is not None:
            self._reporter.message("Close the open Find moved data files dialog first.")
            self.relocate_dialog.show()
            self.relocate_dialog.raise_()
            self.relocate_dialog.activateWindow()
            return
        try:
            relocator = Relocator(json_path)
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            self._reporter.message(f"could not open {json_path}: {exc}", Qgis.MessageLevel.Critical)
            return
        dialog = RelocateDialog(relocator, parent=self.iface.mainWindow())
        self.relocate_dialog = dialog

        def finished(result: int) -> None:
            try:
                if result == QDialog.DialogCode.Accepted:
                    self._open_relocated(json_path, dialog.found())
            except Exception as exc:  # noqa: BLE001 -- a slot must never raise
                self._reporter.message(
                    f"could not open {json_path}: {exc}", Qgis.MessageLevel.Critical
                )
            finally:
                if self.relocate_dialog is dialog:
                    self.relocate_dialog = None
                dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.show()

    def _open_relocated(self, json_path: Path, found: dict[str, Path]) -> None:
        """Open the site with the files found in new places, dirty, so the
        next save records them. The dialog is modeless, so the site open
        behind it may have gained unsaved changes since Open site... asked."""
        assert self.session is not None
        if self.session.dirty and not self.save_with_prompt(ask_first=True):
            return
        try:
            self.session.open_site(json_path, relocated=found)
        except Exception as exc:  # noqa: BLE001 -- as open_site() above
            self._reporter.message(f"could not open {json_path}: {exc}", Qgis.MessageLevel.Critical)
            return
        self._after_open()
        assert self.session.site is not None
        # One new key per file that really moved; a file found back at its
        # old place changes nothing and is not counted.
        n = len(set(self.session.site.relocated_keys.values()))
        if n:
            self._reporter.message(
                f"{'1 file was' if n == 1 else f'{n} files were'} found in new places. "
                "Save the site to record them."
            )

    def _after_open(self) -> None:
        """Move the map onto the site just opened and report what the load repaired."""
        assert self.session is not None and self.session.site is not None
        self._zoom_pending = not self._zoom_to_site()
        notes = self.session.site.load_notes
        if notes:
            # The repair reaches the file at the next save; it marks nothing dirty.
            for note in notes:
                QgsMessageLog.logMessage(note, "nsgeo", Qgis.MessageLevel.Warning)
            n = len(notes)
            summary = (
                "1 processing step in this project had settings that cannot work. "
                "It was turned off, reset or removed; the nsgeo log says what changed."
                if n == 1
                else f"{n} processing steps in this project had settings that cannot work. "
                "They were turned off, reset or removed; the nsgeo log says what changed."
            )
            self._reporter.message(summary, Qgis.MessageLevel.Warning)

    def _zoom_to_site(self) -> bool:
        """Move the map onto the open site (#205). True when it moved, False
        when the site has no grid or GPS line to show. Only an explicit New
        site or Open site... calls this: a QGIS project that restores a site
        keeps the view it was saved with (#78). A failure is reported, not
        raised, and counts as moved, so it is not tried again on every edit."""
        assert self.session is not None and self.session.site is not None
        try:
            return zoom_to_site(
                self.iface.mapCanvas(),
                self.session.site,
                QgsProject.instance().transformContext(),
            )
        except Exception as exc:  # noqa: BLE001 -- reached from slots: Open site...,
            # New site's first grid, and grids_changed/lines_changed, which here
            # always follow an edit the user just made, so the bar is the place.
            self._reporter.message(
                f"could not move the map to the site: {exc}", Qgis.MessageLevel.Warning
            )
            return True

    def zoom_if_pending(self) -> None:
        if not self._zoom_pending or self.session is None or self.session.site is None:
            return
        self._zoom_pending = not self._zoom_to_site()

    def drop_pending_zoom(self) -> None:
        self._zoom_pending = False

    def save_with_prompt(self, *, ask_first: bool = False, allow_cancel: bool = True) -> bool:
        """Save the site. Returns True when the caller may proceed (saved,
        or the user chose to discard). Handles the out-of-tree opt-in.

        Every path that can fail returns False rather than raising: this is
        a QAction.triggered slot, so an uncaught exception here would be
        swallowed by Qt (see the module docstring), and New/Open/unload all
        treat True as "safe to discard the dirty site" -- a failed save
        must never look like one that succeeded.

        `allow_cancel=False` (unload()'s case) drops Cancel from the
        button set entirely rather than showing it and ignoring the
        answer: QGIS cannot be told not to unload the plugin, so a button
        that cannot do what it says must not be offered. new_site() and
        open_site() can genuinely abort their own action, so they keep
        the default of True.

        Without Cancel, that prompt cannot be dismissed either (#24): Qt
        makes a RejectRole or NoRole button the escape button, Save |
        Discard has neither, so Esc and the window close button do
        nothing and the prompt must be answered. That is deliberate, not
        an accident of Qt's auto-detection: an Esc that meant Discard
        would throw away the site on a reflex keypress, and one that
        meant Save would write without being asked. With Cancel in the
        set, Qt makes Cancel the escape button, so dismissing the New or
        Open prompt cancels that action.
        test_only_the_unload_prompt_cannot_be_dismissed pins both.
        """
        assert self.session is not None
        if not self.session.is_open:
            return True
        if ask_first:
            buttons = QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            if allow_cancel:
                buttons |= QMessageBox.StandardButton.Cancel
            answer = QMessageBox.question(
                self.iface.mainWindow(),
                "Unsaved changes",
                "Save the site before continuing?",
                buttons,
            )
            # `allow_cancel` is redundant here (Cancel is only in the button
            # set when it is True, so it cannot be the answer otherwise); kept
            # so the condition reads as the rule it enforces (#25).
            if allow_cancel and answer == QMessageBox.StandardButton.Cancel:
                return False
            if answer == QMessageBox.StandardButton.Discard:
                return True
        try:
            self.session.save()
            return True
        except ProjectError as exc:
            if "allow_absolute" not in str(exc):
                self._reporter.message(str(exc), Qgis.MessageLevel.Critical)
                return False
            answer = QMessageBox.question(
                self.iface.mainWindow(),
                "Files outside the site folder",
                "Some survey files live outside the site folder. Record them by absolute path?\n"
                "The survey file will then only open on machines with the same mount points.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
            try:
                self.session.save(allow_absolute=True)
                return True
            except Exception as exc2:  # noqa: BLE001 -- see the docstring above
                self._reporter.message(
                    f"could not save the site: {exc2}", Qgis.MessageLevel.Critical
                )
                return False
        except Exception as exc:  # noqa: BLE001 -- disk full, permissions,
            # etc.; see the docstring above.
            self._reporter.message(f"could not save the site: {exc}", Qgis.MessageLevel.Critical)
            return False
