"""The Panels menu, its layouts, and tabbing the right-hand panels once.

Holds `PanelLayout`, which `NsgeoPlugin.initGui` builds once every panel
exists. It builds the menu the toolbar's Panels button drops down (#84):
each panel by name, then Profile work, Map work, Show all and Default
layout. `schedule_tabbing` tabs the Map and Surfaces panels onto
Processing once, on a profile that has not had it done yet. The plugin
makes the Panels button itself and puts this menu on it; the panels are
in ui/ (survey_dock.py, profile_dock.py, processing_dock.py, map_dock.py,
surfaces_dock.py).

Its slots guard their bodies, as plugin.py's module docstring explains.
"""

from __future__ import annotations

import contextlib
from typing import Any

from qgis.core import Qgis, QgsSettings
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import QAction, QMenu

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.ui.map_dock import MapDock
from nsgeo_qgis.ui.processing_dock import ProcessingDock
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.surfaces_dock import SurfacesDock
from nsgeo_qgis.ui.survey_dock import SurveyDock

#: Where the one-shot "Slices has been tabbed onto Processing once" flag
#: lives, in the QGIS profile's own settings. See `tabify_slices_dock`.
_TABIFIED_KEY = "nsgeo/slicesDockTabified"
#: The same one-shot flag for tabbing the Surfaces panel onto Slices (a profile that already
#: tabbed Slices still gets the newer panel tabbed once).
_SURFACES_TABIFIED_KEY = "nsgeo/surfacesDockTabified"


class PanelLayout:
    """The Panels menu, its three layouts, and the one-time tabbing."""

    def __init__(
        self,
        iface: Any,
        docks: list[Any],
        survey_dock: SurveyDock,
        profile_dock: ProfileDock,
        processing_dock: ProcessingDock,
        map_dock: MapDock,
        surfaces_dock: SurfacesDock,
        reporter: Reporter,
    ) -> None:
        self.iface = iface
        #: The plugin's own list of its panels, in the order it added them
        #: (Show all's front tab falls out of that order); `unload` empties it.
        self.docks = docks
        self.survey_dock: SurveyDock | None = survey_dock
        self.profile_dock: ProfileDock | None = profile_dock
        self.processing_dock: ProcessingDock | None = processing_dock
        self.map_dock: MapDock | None = map_dock
        self.surfaces_dock: SurfacesDock | None = surfaces_dock
        self._reporter = reporter
        #: Whether this session should still tab the Map panel onto Processing.
        #: Read from settings in `schedule_tabbing`; see `tabify_slices_dock`.
        self._want_tabify = False
        self._want_tabify_surfaces = False
        #: The menu the toolbar's Panels button drops down.
        self.menu: QMenu | None = self._build_panels_menu()

    def dispose(self) -> None:
        """Delete the menu and drop the panels, where `unload` deleted the menu."""
        if self.menu is not None:
            # Parented to the main window, which outlives this plugin; its
            # entries are its children and go with it.
            self.menu.deleteLater()
            self.menu = None
        self.docks = []
        self.survey_dock = None
        self.profile_dock = None
        self.processing_dock = None
        self.map_dock = None
        self.surfaces_dock = None

    def schedule_tabbing(self) -> None:
        """Tab the Map and Surfaces panels onto Processing once, after QGIS
        has restored its own layout (`tabify_slices_dock`)."""
        # Spec 9.2: tabified with Processing rather than a fourth dock
        # competing for screen space. Processing stays the raised tab --
        # this milestone adds a capability, it does not take the screen
        # away from the one people already use.
        #
        # Deferred to the event loop, and NOT done synchronously here:
        # QGIS restores its saved window layout AFTER loading plugins, so
        # a `tabifyDockWidget` called from `initGui()` is silently undone
        # before the user ever sees the window. Measured in a real QGIS
        # 3.44 on this repo's own profile: `tabifiedDockWidgets()` came
        # back empty for both docks at startup (the two panels stacked in
        # one column, as reported from the M11 walkthrough), while the
        # identical call made later, from a timer, tabbed them correctly.
        # Nothing shorter than "after the constructor returns" is
        # sufficient, and a zero-millisecond timer is exactly that.
        #
        # Once only, keyed in the profile's own settings: after the first
        # time, QGIS's restored layout IS the user's answer, and a plugin
        # that re-tabs on every start would overrule anyone who had
        # deliberately dragged the two apart.
        # Decided ONCE, here, and remembered for both attempts below: if
        # the settings flag were re-read inside the slot, the first
        # attempt would set it and the second would then decline to undo
        # QGIS's overwrite.
        self._want_tabify = not QgsSettings().value(_TABIFIED_KEY, False, type=bool)
        self._want_tabify_surfaces = not QgsSettings().value(
            _SURFACES_TABIFIED_KEY, False, type=bool
        )
        if self._want_tabify or self._want_tabify_surfaces:
            # `initializationCompleted` is QGIS's own "startup is over"
            # signal, and restoring the saved window layout is part of
            # that startup -- measured in a real QGIS 3.44 on this repo's
            # profile: our tab was in place at 1.4 s, QGIS's restore wiped
            # it at 2.67 s (the main window resized in the same tick), and
            # `initializationCompleted` fired at 2.95 s. Hence the signal
            # and not a delay: any fixed timeout would be a guess at a
            # number that varies with the machine and the profile.
            self.iface.initializationCompleted.connect(self.tabify_slices_dock)
            # ... and the timer as well, for the OTHER way this plugin
            # gets loaded: enabled by hand from the Plugin Manager, with
            # QGIS long since initialised, `initializationCompleted` has
            # already fired and will never fire again. Nothing overwrites
            # the layout in that case, so this attempt is the one that
            # sticks.
            QTimer.singleShot(0, self.tabify_slices_dock)

    def tabify_slices_dock(self) -> None:
        """Tab the Map panel onto Processing, once, after QGIS has restored its
        own layout.

        Called twice by design (see `schedule_tabbing`) and idempotent, so the
        second call is free when the first already stuck. A slot on both
        a Qt signal and a `QTimer`: it must report rather than raise, and
        it may fire after `unload()` has already run.
        """
        try:
            dock = self.map_dock
            processing = self.processing_dock
            if dock is None or processing is None:
                return
            if sip.isdeleted(dock) or sip.isdeleted(processing):
                return
            main = self.iface.mainWindow()
            if self._want_tabify:
                if dock not in main.tabifiedDockWidgets(processing):
                    main.tabifyDockWidget(processing, dock)
                processing.raise_()
                QgsSettings().setValue(_TABIFIED_KEY, True)
            # Surfaces joins the Map panel's tab group (a first start, or a profile from before it).
            surfaces = self.surfaces_dock
            if self._want_tabify_surfaces and surfaces is not None and not sip.isdeleted(surfaces):
                if surfaces not in main.tabifiedDockWidgets(dock):
                    main.tabifyDockWidget(dock, surfaces)
                    if self._want_tabify:
                        processing.raise_()  # Processing stays the raised tab on a first start
                QgsSettings().setValue(_SURFACES_TABIFIED_KEY, True)
        except Exception as exc:  # noqa: BLE001 -- a QTimer.timeout slot
            self._reporter.message(
                f"could not tab the Map and Surfaces panels: {exc}", Qgis.MessageLevel.Warning
            )

    def _build_panels_menu(self) -> QMenu:
        """#84: the toolbar's Panels button -- each panel by name, then
        three layouts.

        The entries are this plugin's own actions, not the docks'
        `toggleViewAction()`s: those take their text from the panel's
        title, and the Profile panel's title names the open line. Each
        entry is ticked from its dock's `toggleViewAction`, which Qt keeps
        in step however the panel is closed -- its own close button,
        View ▸ Panels, or this menu.

        A layout only opens and closes panels; Qt keeps a closed panel's
        place (its tab group, its size) for when it is opened again.
        """
        main = self.iface.mainWindow()
        menu = QMenu(main)
        named = (
            ("Survey", self.survey_dock),
            ("Profile", self.profile_dock),
            ("Processing", self.processing_dock),
            ("Map", self.map_dock),
            ("Surfaces", self.surfaces_dock),
        )
        for text, dock in named:
            entry = menu.addAction(text)
            entry.setCheckable(True)
            view = dock.toggleViewAction()
            entry.setChecked(view.isChecked())
            view.toggled.connect(entry.setChecked)
            entry.triggered.connect(
                lambda checked, d=dock, e=entry: self._set_panel_open(d, e, checked)
            )
        menu.addSeparator()
        profile_work = menu.addAction("Profile work")
        profile_work.triggered.connect(
            lambda: self._apply_layout((self.survey_dock, self.profile_dock))
        )
        map_work = menu.addAction("Map work")
        map_work.triggered.connect(lambda: self._apply_layout((self.survey_dock, self.map_dock)))
        menu.addAction("Show all").triggered.connect(self._show_all_panels)
        menu.addAction("Default layout").triggered.connect(self._default_layout)
        return menu

    def _set_panel_open(self, dock: Any, entry: QAction, checked: bool) -> None:
        """A panel's entry in the Panels menu was ticked or unticked.

        Ticked: open AND in front. Qt alone reopens a tabbed panel behind
        the current tab, where the tick would look as if it did nothing.
        Unticked: `close()`, as the panel's own close button does -- not
        `setUserVisible(False)`, which does nothing to a panel that is
        open behind another tab.
        """
        try:
            if checked:
                dock.setUserVisible(True)
            else:
                dock.close()
        except Exception as exc:  # noqa: BLE001 -- a QAction.triggered slot
            verb = "open" if checked else "close"
            self._reporter.message(
                f"could not {verb} the {entry.text()} panel: {exc}", Qgis.MessageLevel.Warning
            )
            # The click has already flipped the tick; put it back to what
            # the panel actually is -- if the panel is still there to ask.
            with contextlib.suppress(Exception):
                entry.setChecked(dock.toggleViewAction().isChecked())

    def _apply_layout(self, keep: tuple[Any, ...]) -> None:
        """Profile work / Map work: the panels in `keep` open and in
        front, every other nsgeo panel closed. QGIS's own panels are left
        as they are."""
        try:
            for dock in self.docks:
                if dock not in keep:
                    dock.close()
            for dock in keep:
                dock.setUserVisible(True)
        except Exception as exc:  # noqa: BLE001 -- a QAction.triggered slot
            self._reporter.message(f"could not change the panels: {exc}", Qgis.MessageLevel.Warning)

    def _show_all_panels(self) -> None:
        """Show all: every nsgeo panel open, and none pulled in front.

        Which of Processing and Map ends up in front falls out of Qt
        and the order of `self.docks`: with both closed, the first one
        shown takes the front -- Processing, as at start-up; with one of
        them already open (after Map work, say), that one stays.
        """
        try:
            for dock in self.docks:
                dock.show()
        except Exception as exc:  # noqa: BLE001 -- a QAction.triggered slot
            self._reporter.message(f"could not show the panels: {exc}", Qgis.MessageLevel.Warning)

    def _right_tab_docks(self) -> list[Any]:
        """The panels that share the right-hand tab group, the first
        being the one the rest are tabbed onto and the one left in front."""
        return [self.processing_dock, self.map_dock, self.surfaces_dock]

    def _default_layout(self) -> None:
        """Default layout (#244): every nsgeo panel back in its place --
        Survey on the left, Profile at the bottom, the rest tabbed on the
        right with Processing in front. A panel that was closed stays
        closed; QGIS's own panels are left alone.

        Uses the main window's `addDockWidget`, not `iface`'s, which would
        register the panel a second time.
        """
        closed: list[Any] = []
        try:
            closed = [d for d in self.docks if d.isHidden()]
            main = self.iface.mainWindow()
            for dock in self.docks:
                if dock.isFloating():
                    dock.setFloating(False)
            main.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.survey_dock)
            main.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.profile_dock)
            tabs = self._right_tab_docks()
            for dock in tabs:
                main.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            for dock in tabs[1:]:
                main.tabifyDockWidget(tabs[0], dock)
            tabs[0].raise_()
        except Exception as exc:  # noqa: BLE001 -- a QAction.triggered slot
            self._reporter.message(
                f"could not put the panels back: {exc}", Qgis.MessageLevel.Warning
            )
        finally:
            # Qt may show a dock it re-adds; this keeps a closed panel closed,
            # even after a half-applied layout.
            for dock in closed:
                with contextlib.suppress(Exception):
                    dock.close()
