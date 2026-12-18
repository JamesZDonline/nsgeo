"""Offscreen QGIS for tests that construct widgets and layers.

Skips the whole directory when `qgis` is not importable, so the normal CI
matrix (no QGIS) stays green while `.venv-qgis` and the Docker job run it.
"""

from __future__ import annotations

import gc
import os
import sys
import traceback
import zlib
from typing import Any

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qgis_core = pytest.importorskip("qgis.core")

# `pytest -m real_data` runs the tests CI cannot; see real_data_marks.py.
from real_data_marks import (  # noqa: E402,F401
    pytest_collection_modifyitems,
    pytest_configure,
    pytest_runtest_makereport,
)


@pytest.fixture(scope="session")
def qgis_app():
    from qgis.core import QgsApplication

    QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", "/usr"), True)
    app = QgsApplication([], False)
    app.initQgis()
    yield app
    # A parentless dialog left in a reference cycle would otherwise be collected after
    # exitQgis(), and its destruction then crashes the process.
    gc.collect()
    app.exitQgis()


class _FakeSignal:
    """Enough of a pyqtSignal for `FakeIface` to carry one.

    `FakeIface` is a plain object, not a QObject, so it cannot declare a
    real `pyqtSignal`; promoting it to QObject would change the lifetime
    of every fixture in this suite for one signal. Connect/emit is all the
    plugin asks of `initializationCompleted`, and `disconnect` raises on an
    unknown slot exactly as Qt's does, because the plugin's `unload()`
    suppresses precisely that.
    """

    def __init__(self) -> None:
        self._slots: list = []

    def connect(self, slot) -> None:
        self._slots.append(slot)

    def disconnect(self, slot=None) -> None:
        if slot is None:
            self._slots.clear()
        else:
            self._slots.remove(slot)  # raises if never connected, as Qt does

    def emit(self, *args) -> None:
        for slot in list(self._slots):
            slot(*args)


class _CameraRecorder:
    """The 3-D view's camera controller: records where it was asked to look."""

    def __init__(self) -> None:
        self.poses: list = []

    def setLookingAtMapPoint(self, *args) -> None:  # noqa: N802 -- QGIS's name
        self.poses.append(args)


class _LegacyCameraRecorder:
    """QGIS 3.40's camera controller: no `setLookingAtMapPoint`, only `resetView(distance)`."""

    def __init__(self) -> None:
        self.resets: list = []

    def resetView(self, distance) -> None:  # noqa: N802 -- QGIS's name
        self.resets.append(distance)


def _make_fake_canvas3d(legacy_camera=False):
    """A `QObject` standing in for QGIS's `Qgs3DMapCanvas`, which hangs under offscreen.

    As QGIS does, it copies the map's layers into its settings when made and whenever the
    project gains or loses layers. The FakeIface's `QgsMapCanvas` has no layer-tree bridge (its
    `layers()` is always empty), so the checked layers of the layer tree stand for them."""
    from qgis._3d import Qgs3DMapSettings
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QObject

    class FakeCanvas3D(QObject):
        def __init__(self) -> None:
            super().__init__()
            self._settings = Qgs3DMapSettings()
            self._camera = _LegacyCameraRecorder() if legacy_camera else _CameraRecorder()
            self._project = QgsProject.instance()
            self._copy_layers()
            self._project.layersAdded.connect(self._copy_layers)
            self._project.layersRemoved.connect(self._copy_layers)
            self.destroyed.connect(self._unhook)

        def _copy_layers(self, *_) -> None:
            self._settings.setLayers(self._project.layerTreeRoot().checkedLayers())

        def _unhook(self, *_) -> None:
            try:
                self._project.layersAdded.disconnect(self._copy_layers)
                self._project.layersRemoved.disconnect(self._copy_layers)
            except (TypeError, RuntimeError):
                pass

        def mapSettings(self):  # noqa: N802 -- QGIS's name
            return self._settings

        def cameraController(self):  # noqa: N802 -- QGIS's name
            return self._camera

    return FakeCanvas3D()


class FakeIface:
    """The parts of QgisInterface the plugin touches."""

    def __init__(self) -> None:
        #: QGIS emits this when startup -- INCLUDING restoring the saved
        #: window layout -- is over. See `PanelLayout.tabify_slices_dock`.
        self.initializationCompleted = _FakeSignal()
        #: QGIS emits this with the new current layer (or None).
        self.currentLayerChanged = _FakeSignal()
        self._active_layer = None
        from qgis.gui import QgsMapCanvas, QgsMessageBar
        from qgis.PyQt.QtWidgets import QMainWindow

        self._main = QMainWindow()
        self._canvas = QgsMapCanvas(self._main)
        self._main.setCentralWidget(self._canvas)
        self._bar = QgsMessageBar(self._main)
        self.docks: list = []
        self.toolbars: list = []
        self.menu_actions: list = []
        #: `(layer, page)` for each `showLayerProperties` call (#180).
        self.layer_properties: list = []
        #: The fake 3-D views (M16 C), by name: what is open now, and every one ever made.
        self.canvases3d: dict = {}
        self.dialogs3d: dict = {}
        self.created3d = 0
        #: Host new views in a `QDockWidget`, not a `QDialog`; answer None to every create.
        self.dock3d = False
        self.refuse3d = False
        #: Make new views' camera controllers QGIS 3.40's (no `setLookingAtMapPoint`).
        self.legacy_camera3d = False

    def _make_holder(self, name, title=None):
        """The top-level window (a `QDialog`, or a `QDockWidget` when `dock3d` is set) that holds
        a 3-D view; `title` carries a title across a swap, as QGIS's dock toggle does."""
        from qgis.PyQt.QtWidgets import QDialog, QDockWidget

        class _Dialog(QDialog):
            raised = 0

            def raise_(self) -> None:
                self.raised += 1
                super().raise_()

        class _Dock(QDockWidget):
            raised = 0

            def raise_(self) -> None:
                self.raised += 1
                super().raise_()

        holder = _Dock() if self.dock3d else _Dialog()
        holder.setWindowTitle(title if title is not None else name)
        return holder

    def swap_holder3d(self, name):
        """Dock (or undock) the view as the user does: a new holder, titled with the view's
        ORIGINAL name, as QgsDockableWidgetHelper does (it re-applies the title it stored)."""
        from qgis.PyQt import sip

        old = self.dialogs3d[name]
        self.dock3d = not self.dock3d
        self.dialogs3d[name] = self._make_holder(name)
        sip.delete(old)

    def createNewMapCanvas3D(self, name):  # noqa: N802 -- QGIS's name
        """A fake canvas and its window titled `name`, as the real call makes; None, as QGIS
        answers, when a view of that name is open (names are unique) or `refuse3d` is set."""
        if self.refuse3d or name in self.canvases3d:
            return None
        canvas = _make_fake_canvas3d(self.legacy_camera3d)
        self.canvases3d[name] = canvas
        self.dialogs3d[name] = self._make_holder(name)
        self.created3d += 1
        return canvas

    def closeMapCanvas3D(self, name):  # noqa: N802 -- QGIS's name
        """Delete both, so `destroyed` fires, as closing the real view does."""
        from qgis.PyQt import sip

        canvas = self.canvases3d.pop(name, None)
        dialog = self.dialogs3d.pop(name, None)
        if canvas is not None and not sip.isdeleted(canvas):
            sip.delete(canvas)
        if dialog is not None and not sip.isdeleted(dialog):
            sip.delete(dialog)

    def mapCanvases3D(self):  # noqa: N802 -- QGIS's name
        return list(self.canvases3d.values())

    def mainWindow(self):
        return self._main

    def mapCanvas(self):
        return self._canvas

    def messageBar(self):
        return self._bar

    def activeLayer(self):
        return self._active_layer

    def showLayerProperties(self, layer, page=""):
        """Records the request; QGIS would open its modal dialog here."""
        self.layer_properties.append((layer, page))

    def setActiveLayer(self, layer):
        """As QGIS: a change of layer announces itself."""
        if layer is not self._active_layer:
            self._active_layer = layer
            self.currentLayerChanged.emit(layer)

    def addToolBar(self, name):
        from qgis.PyQt.QtWidgets import QToolBar

        tb = QToolBar(name, self._main)
        self._main.addToolBar(tb)
        self.toolbars.append(tb)
        return tb

    def addDockWidget(self, area, dock):
        self._main.addDockWidget(area, dock)
        self.docks.append(dock)

    def removeDockWidget(self, dock):
        self._main.removeDockWidget(dock)
        if dock in self.docks:
            self.docks.remove(dock)

    def addPluginToMenu(self, name, action):
        self.menu_actions.append((name, action))

    def removePluginMenu(self, name, action):
        self.menu_actions.remove((name, action))


@pytest.fixture
def fake_iface(qgis_app):
    return FakeIface()


def _real_canvas(fake_iface, crs, extent):
    """The FakeIface canvas, shown offscreen at 800 x 600 px, looking at
    `extent` (a QgsRectangle in `crs`), with its events processed.

    When the extent is 800 x 600 map units in a metric CRS the canvas must
    come out at exactly 1 m per pixel; that is asserted here so a pixel
    tolerance in a test cannot pass by accident. For any other extent
    (a lon/lat box, say) the caller asserts what it needs.
    """
    from qgis.core import Qgis, QgsApplication

    canvas = fake_iface.mapCanvas()
    fake_iface.mainWindow().show()
    # Fixed, not resize(): the main window's layout would otherwise win.
    canvas.setFixedSize(800, 600)
    QgsApplication.processEvents()
    # ... and the canvas's own frame takes a pixel or two off each side, so
    # grow the widget until the *map* is 800 x 600 px.
    inner = canvas.mapSettings().outputSize()
    canvas.setFixedSize(
        800 + canvas.width() - inner.width(), 600 + canvas.height() - inner.height()
    )
    QgsApplication.processEvents()
    assert (
        canvas.mapSettings().outputSize().width(),
        canvas.mapSettings().outputSize().height(),
    ) == (800, 600)
    canvas.setDestinationCrs(crs)
    canvas.setExtent(extent)
    QgsApplication.processEvents()
    metric = crs.mapUnits() == Qgis.DistanceUnit.Meters
    # approx, not ==: an extent built around real coordinates (518204.112 -
    # 400, say) is 800 m wide only to within rounding, and an exact compare
    # would skip the guard silently for exactly the extents tests use.
    if metric and extent.width() == pytest.approx(800) and extent.height() == pytest.approx(600):
        assert canvas.mapUnitsPerPixel() == pytest.approx(1.0)
    return canvas


@pytest.fixture
def real_iface(qgis_app):
    """A fresh `FakeIface` whose canvas is `_real_canvas`, for a plugin flow
    that needs the shown canvas and the iface together (the plugin is built
    from the iface). Each window it shows is closed after."""
    shown: list = []

    def make(crs, extent):
        iface = FakeIface()
        shown.append(iface)
        _real_canvas(iface, crs, extent)
        return iface

    yield make
    for iface in shown:
        iface.mainWindow().close()
        iface.mainWindow().deleteLater()


@pytest.fixture
def real_canvas(real_iface):
    """`_real_canvas` as a fixture: each window it shows is closed after."""

    def make(crs, extent):
        return real_iface(crs, extent).mapCanvas()

    return make


@pytest.fixture(autouse=True)
def _no_unhandled_modals(monkeypatch):
    """Every test in this tier defaults to *forbidding* a real modal.

    QMessageBox.question()/warning()/information(),
    QFileDialog.getOpenFileName()/getOpenFileNames()/getExistingDirectory(),
    QInputDialog.getText(), QDialog.exec(), and QMenu.exec() all block
    indefinitely under QT_QPA_PLATFORM=offscreen -- there is no window
    manager to click a button, so a test that triggers one by accident
    would hang the whole suite rather than fail fast. A test that means to
    trigger one must use the `answer_modal` fixture
    (QMessageBox/QFileDialog/QInputDialog, and QMenu.exec, which it answers
    with the chosen QAction or None) or the `drive_dialog` fixture
    (QDialog.exec only) below, which override this guard for exactly the
    call they are told to expect. `drive_dialog` cannot stand in for
    QMenu.exec: it returns the instance's `result()`, which only QDialog
    has.

    `QFileDialog.getSaveFileName` joined the forbidden list below in
    Task 6 (M11), which is the first caller of it anywhere in this
    codebase (`plugin.py`'s "Save cube..." and "Export GeoTIFF..."
    handlers) -- closing the same gap for it, alongside the three
    `getOpen*`/`getExistingDirectory` calls already here, before some
    later test that never meant to trigger a real modal could hang the
    whole suite on it instead of failing fast.

    QMenu.exec() is listed separately from QDialog.exec() because it is a
    separate function: verified against this Qt build, `'exec' in
    QMenu.__dict__` is True, so QMenu defines its own and patching
    QDialog's does not cover it. That gap was real -- `SurveyDock.
    _on_context_menu` calls `menu.exec(...)`, the one reachable modal path
    the guard missed, so a test of the survey tree's context menu would
    have hung the suite instead of failing fast. Both `exec` and the
    PyQt5-only `exec_` spelling are forbidden for each class, because they
    are distinct objects (`QDialog.exec is QDialog.exec_` is False) and
    production code calling the other spelling would otherwise slip past.

    Raising is strictly stronger than the alternative of returning some
    default answer: nothing before this asserted that a prompt appeared
    at all, let alone with which buttons, so a silently-supplied default
    would mask exactly the kind of bug this guard exists to catch. This
    is also why QDialog.exec() is forbidden here rather than given a
    default DialogCode: a test that never drives the dialog would
    otherwise see it silently "Accepted" or "Rejected" and assert on
    fields nothing actually set.

    `QTest.mouseDClick` is forbidden here too, for an unrelated but
    similarly repo-wide reason: verified directly, it corrupts mouse state
    in this offscreen-QPA environment that outlives both the widget and
    the test -- a `QTest.mouseDClick` in one test reproducibly blocked a
    plain, buttonless `QTest.mouseMove` on a *different* widget in the
    *next* test, in a different file, with `mouseMoveEvent` silently never
    firing (see `plugin_testing.send_double_click` for the full account
    and the fix -- a shared helper any test in this tier can import,
    unlike a private one local to a single file). A hazard like that is
    worth making unrepresentable here, the same way a real modal already
    is, rather than trusting every future test in this tier to remember
    not to call it.
    """
    from plugin_testing import forbid
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox

    for cls, name in (
        (QMessageBox, "question"),
        (QMessageBox, "warning"),
        (QMessageBox, "information"),
        (QFileDialog, "getOpenFileName"),
        (QFileDialog, "getOpenFileNames"),
        (QFileDialog, "getExistingDirectory"),
        (QFileDialog, "getSaveFileName"),
        (QDialog, "exec"),
        (QDialog, "exec_"),
        (QMenu, "exec"),
        (QMenu, "exec_"),
        (QInputDialog, "getText"),
        (QInputDialog, "getItem"),
    ):
        forbid(monkeypatch, cls, name)
    forbid(
        monkeypatch,
        QTest,
        "mouseDClick",
        reason="QTest.mouseDClick corrupts mouse state that outlives this test -- "
        "use plugin_testing.send_double_click instead",
    )


@pytest.fixture(autouse=True)
def _no_swallowed_slot_exceptions(monkeypatch):
    """Fail any test that let an exception escape a Qt slot.

    PyQt cannot propagate an exception raised inside a slot back to
    whatever emitted the signal: the emit came from C++, and there is no
    Python frame to unwind into. What it does instead is build-dependent,
    and that is the whole problem. This build (PyQt 5.15.10) hands the
    exception to `sys.excepthook`, prints a traceback to stderr, and
    carries on -- so the test still reports PASSED. The CI container's
    build routes the same exception to `qFatal()`, which calls `abort()`.
    That is exactly how two tests in `test_plugin_processing_dock.py`
    stayed green here for four tasks while job `plugin-qgis` died with
    `Aborted (core dumped)` at the first of them, taking every test after
    it down unrun.

    Recording the hook and failing the test turns that whole class of bug
    into a local red test instead of a CI-only abort -- including a
    `_no_unhandled_modals` AssertionError raised inside a slot, which is
    the one place that guard could otherwise be reported and ignored.
    `sys.unraisablehook` is covered for the same reason: an exception
    escaping a `__del__` or a weakref callback (Qt object teardown is full
    of both) never reaches `sys.excepthook` at all.

    There is deliberately no opt-out fixture. A test that means to provoke
    an exception inside a slot should assert on the observable consequence
    -- "a traceback was printed to stderr" is not something any test can
    assert on, which is precisely why this hole existed.
    """
    escaped: list[str] = []

    def _excepthook(exc_type: Any, exc: BaseException, tb: Any) -> None:
        escaped.append("".join(traceback.format_exception(exc_type, exc, tb)))

    def _unraisablehook(unraisable: Any) -> None:
        escaped.append(
            f"unraisable in {unraisable.object!r}:\n"
            + "".join(
                traceback.format_exception(
                    unraisable.exc_type, unraisable.exc_value, unraisable.exc_traceback
                )
            )
        )

    monkeypatch.setattr(sys, "excepthook", _excepthook)
    monkeypatch.setattr(sys, "unraisablehook", _unraisablehook)
    yield
    if escaped:
        pytest.fail(
            f"{len(escaped)} exception(s) escaped a Qt slot and were swallowed. "
            "This build prints them and carries on; the CI container turns the "
            "first one into qFatal() and aborts the whole job:\n\n" + "\n".join(escaped),
            pytrace=False,
        )


@pytest.fixture
def message_log(qgis_app):
    """Captured `QgsMessageLog` messages, for the life of this test only.

    `QgsApplication.messageLog()` is a session-scoped singleton, so a
    connection left dangling would keep accumulating every later test's
    messages into this one's list for the rest of the (also
    session-scoped) `qgis_app` fixture. Disconnected on teardown.

    Previously duplicated, with only the docstring differing, across
    `test_plugin_layers.py`, `test_plugin_profile_view.py`,
    `test_plugin_profile_dock.py`, and `test_plugin_param_form.py`;
    consolidated here so every test in this tier gets it for free, with
    no import needed, the same way `fake_iface`/`answer_modal` already are.
    """
    from plugin_testing import connect_message_log

    messages: list[str] = []
    disconnect = connect_message_log(lambda msg, tag, level: messages.append(msg))
    yield messages
    disconnect()


@pytest.fixture
def answer_modal(monkeypatch):
    """Opt-in override of `_no_unhandled_modals` for one expected modal.

    `calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)`
    makes the next (and every later) call to `QMessageBox.question` in this
    test return that answer instead of raising, and appends each call's
    `(args, kwargs)` to the returned list -- so a test can supply the
    answer and still assert on what was actually shown (title, text,
    button set).
    """

    def _install(cls: type, name: str, value: object) -> list[tuple[tuple, dict]]:
        calls: list[tuple[tuple, dict]] = []

        def _fake(*args: object, **kwargs: object) -> object:
            calls.append((args, kwargs))
            return value

        monkeypatch.setattr(cls, name, staticmethod(_fake))
        return calls

    return _install


@pytest.fixture
def drive_dialog(monkeypatch):
    """Opt-in override of `_no_unhandled_modals` for `QDialog.exec()` only.

    Unlike `answer_modal`'s targets, `QDialog.exec()` is an *instance*
    method, and a real dialog needs its fields set and its buttons
    clicked before it can be answered -- there is no single fixed
    "value" to return the way there is for `QMessageBox.question()`.

    `calls = drive_dialog(QDialog, "exec", lambda dialog: dialog.accept())`
    makes the next (and every later) call to `cls.exec` run
    `driver(dialog_instance)` -- so a test can set fields and click
    buttons on the real dialog, exactly as a user would -- and then
    return `dialog_instance.result()` (DialogCode.Accepted/Rejected,
    whichever `driver` chose) instead of blocking in a real modal event
    loop. Each call's dialog instance is appended to the returned list,
    so a test can still assert on which dialog was shown.

    A modeless dialog that the plugin `show()`s and answers on `finished`
    (a velocity dialog, #185) is driven the same way through its own class's
    `show`: `drive_dialog(VelocityDialog, "show", driver)` runs `driver` in
    place of showing it, and `finished` runs the plugin's ending there and
    then, as a click would.

    Not for `QMenu.exec()`: a QMenu has no `result()`, so this would
    raise. A menu is answered with `answer_modal(QMenu, "exec", action)`
    instead, as the survey tree's context-menu tests do.
    """

    def _install(cls: type, name: str, driver: Any) -> list[object]:
        calls: list[object] = []

        def _fake(self: object, *args: object, **kwargs: object) -> int:
            calls.append(self)
            driver(self)
            return self.result()  # type: ignore[attr-defined]

        monkeypatch.setattr(cls, name, _fake)
        return calls

    return _install


# ---- M12: a three-grid site -------------------------------------------------

#: Three adjacent 6 x 6 m grids, west to east, in the site's CRS (A's, as
#: the first grid). Lines run along y at 1.5 m spacing, starting 0.8 m in
#: from each grid's west edge and ending 0.7 m short of its east edge, so
#: both sides of every shared edge have a line within the seam width
#: (`SEAM_WIDTH_SPACINGS` x 1.5 m = 2.25 m) and real seams are found.
SITE3_CRS = "EPSG:32616"
SITE3_SPACING = 1.5
SITE3_ORIGINS = {"A": (500.0, 700.0), "B": (506.0, 700.0), "C": (512.0, 700.0)}
SITE3_OFFSETS = (0.8, 2.3, 3.8, 5.3)
SITE3_PRESETS = {
    "p": [
        {"step": "time_zero", "params": {}, "enabled": True},
        {"step": "dewow", "params": {}, "enabled": True},
        {"step": "gain_agc", "params": {}, "enabled": True},
    ],
    # No gain step, so a grid recorded at a different gain still shows it.
    "raw": [
        {"step": "time_zero", "params": {}, "enabled": True},
        {"step": "dewow", "params": {}, "enabled": True},
    ],
}


class Site3:
    """`site3`'s session and the sources it is usually asked for."""

    def __init__(self, session: Any, json_path: Any) -> None:
        self.session = session
        #: Saved, so a test can close the site and open it again.
        self.json_path = json_path

    def keys(self, grid_id: str) -> tuple[str, ...]:
        return tuple(
            self.session.line_key(line)
            for line in self.session.site.lines
            if line.placement.grid_id == grid_id
        )

    def choice(self, grid_id: str, preset: str = "p", transform: str = "amp_envelope") -> Any:
        from nsgeo_qgis.slices_plan import SourceChoice

        return SourceChoice(
            grid_id=grid_id, preset=preset, transform=transform, line_keys=self.keys(grid_id)
        )

    def source(self, grids: str = "ABC", preset: str = "p", transform: str = "amp_envelope") -> Any:
        from nsgeo_qgis.slices_plan import SiteSource

        return SiteSource(
            transform=transform, grids=tuple(self.choice(g, preset, transform) for g in grids)
        )


@pytest.fixture
def site3_factory(qgis_app, tmp_path):
    """Build `site3`, optionally varied.

    `samples` gives a grid's lines fewer samples (a shorter time range at
    the same sample interval); `scale` multiplies a grid's recorded
    amplitudes; `crs` re-declares a grid in another CRS at the same place
    on the ground (its origin is transformed, its azimuth kept);
    `same_data` gives every grid's i-th line the same samples, so grids
    differ only by what `scale` does to them.
    """
    from nsgeo.geometry.grid import Grid
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.model.survey import Line
    from nsgeo_qgis.session import SiteSession
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsCoordinateTransform,
        QgsPointXY,
        QgsProject,
    )
    from tests.synthetic import write_dzt

    built = 0

    def build(
        *,
        samples: dict[str, int] | None = None,
        scale: dict[str, float] | None = None,
        crs: dict[str, str] | None = None,
        same_data: bool = False,
    ) -> Site3:
        nonlocal built
        built += 1
        root = tmp_path / f"site3_{built}"
        root.mkdir()
        session = SiteSession()
        session.new_site(root)
        lines = []
        for grid_id, origin in SITE3_ORIGINS.items():
            grid_crs = (crs or {}).get(grid_id, SITE3_CRS)
            if grid_crs != SITE3_CRS:
                transform = QgsCoordinateTransform(
                    QgsCoordinateReferenceSystem(SITE3_CRS),
                    QgsCoordinateReferenceSystem(grid_crs),
                    QgsProject.instance(),
                )
                moved = transform.transform(QgsPointXY(*origin))
                origin = (moved.x(), moved.y())
            session.add_grid(Grid(grid_id, origin, 0.0, 6.0, 6.0, grid_crs, SITE3_SPACING))
            n_samples = (samples or {}).get(grid_id, 512)
            gain = (scale or {}).get(grid_id, 1.0)
            for i, offset in enumerate(SITE3_OFFSETS):
                seed = f"{'A' if same_data else grid_id}{i}"
                rng = np.random.default_rng(zlib.crc32(seed.encode()))
                data = rng.normal(size=(n_samples, 60)) * 1e6
                data[40:44, :] = 5e6
                folder = root / "raw" / grid_id
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / f"FILE__00{i + 1}.DZT"
                write_dzt(
                    path,
                    (data * gain).astype(np.int32),
                    traces_per_metre=10.0,
                    range_ns=110.864 * n_samples / 512,
                )
                placement = GridPlacement(grid_id, "y", offset, 0.05, 1, path.stem)
                lines.append(Line.open(path, placement))
        session.add_lines(lines)
        for name, steps in SITE3_PRESETS.items():
            session.site.presets[name] = [dict(s) for s in steps]
        session.save()
        return Site3(session, session.json_path)

    return build


@pytest.fixture
def site3(site3_factory):
    """Three adjacent 6 x 6 m synthetic grids, A, B and C, four lines each."""
    return site3_factory()


# ---- M19: a site with GPR and magnetometer grids ----------------------------


@pytest.fixture
def mag_site(qgis_app, tmp_path):
    """A GPR grid `G1` (20 x 20 m, two synthetic DZT lines), a mag grid `M1`
    (4 x 4 m at (100, 100)) holding a synthetic Grad601 file, and an empty
    mag grid `M2` (4 x 4 m at (104, 100)). Yields `(session, root)`."""
    from nsgeo.geometry.grid import Grid
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.mag import MagFile, MagSetup
    from nsgeo.model.survey import Line
    from nsgeo_qgis.session import SiteSession
    from plugin_testing import synthetic_dzt, synthetic_grad601

    root = tmp_path / "mag_site"
    root.mkdir()
    session = SiteSession()
    session.new_site(root)
    session.add_grid(Grid("G1", (500.0, 700.0), 0.0, 20.0, 20.0, "EPSG:32616", 1.0))
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    session.add_grid(Grid("M2", (104.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    lines = []
    for i, offset in enumerate((3.0, 8.0)):
        path = synthetic_dzt(root / "raw" / "G1", f"FILE__00{i + 1}.DZT")
        lines.append(Line.open(path, GridPlacement("G1", "y", offset, 0.05, 1, path.stem)))
    session.add_lines(lines)
    m1 = synthetic_grad601(root / "raw" / "mag", "m1.dat")
    session.mag.set_mag_file(MagFile.open(m1, "M1", MagSetup()))
    session.save()
    yield session, root


@pytest.fixture
def synth_site(qgis_app, tmp_path):
    """Two synthetic lines on a 3 x 12 m grid, in a site folder with a space in its path:
    for tests that prepare nothing real (they run on CI). Yields `(session, dock, export)`."""
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.model.survey import Line
    from nsgeo_qgis.paraview_export import ParaViewExport
    from nsgeo_qgis.session import SiteSession
    from plugin_testing import GRID, STEPS_ZERO, Dock, synthetic_dzt

    folder = tmp_path / "my site"
    folder.mkdir()
    session = SiteSession()
    session.new_site(folder)
    session.add_grid(GRID)
    lines = []
    for i in range(2):
        path = synthetic_dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT", n_traces=60)
        lines.append(Line.open(path, GridPlacement("Grid A", "y", 0.5 + i, 0.0, 1, path.stem)))
    session.add_lines(lines)
    session.site.presets["p"] = list(STEPS_ZERO)
    dock = Dock(session)
    yield session, dock, ParaViewExport(session, dock)
    dock.dispose()


@pytest.fixture
def built_site(synth_site):
    """`(session, dock, export, layers, surfaces)`; surfaces build through `export`."""
    from nsgeo_qgis.layers import SiteLayers
    from nsgeo_qgis.surfaces import Surfaces
    from qgis.core import QgsProject

    session, dock, export = synth_site
    project = QgsProject.instance()
    project.clear()
    layers = SiteLayers(session, project=project)
    layers.refresh()  # the site is already open
    surfaces = Surfaces(session, layers, export_for=lambda: export)
    yield session, dock, export, layers, surfaces
    layers.detach()
    project.clear()


@pytest.fixture
def surface_plugin(fake_iface, tmp_path, answer_modal):
    """The plugin over a synthetic site (two lines on `Grid A`, a preset `p`) with four saved
    picks on its picks layer, none in a surface. Yields the plugin; `plugin.pick_fids` lists
    the picks' fids in the order `PICKS` gives them."""
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.model.survey import Line
    from nsgeo_qgis.plugin import NsgeoPlugin
    from nsgeo_qgis.session_parts.picks import Pick
    from plugin_testing import GRID, STEPS_ZERO, synthetic_dzt
    from qgis.core import QgsProject, QgsSettings
    from qgis.PyQt.QtWidgets import QMessageBox

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    QgsProject.instance().clear()
    QgsSettings().setValue("nsgeo/slicesDockTabified", False)
    QgsSettings().setValue("nsgeo/surfacesDockTabified", False)
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    session = plugin.session
    folder = tmp_path / "my site"
    folder.mkdir()
    session.new_site(folder)
    session.add_grid(GRID)
    lines = []
    for i in range(2):
        path = synthetic_dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT", n_traces=60)
        lines.append(Line.open(path, GridPlacement("Grid A", "y", 0.5 + i, 0.0, 1, path.stem)))
    session.add_lines(lines)
    session.site.presets["p"] = list(STEPS_ZERO)
    keys = session.keys()
    before = {f.id() for f in plugin.layers.layers["picks"].dataProvider().getFeatures()}
    for line, trace, time_ns in [(0, 5, 10.0), (0, 55, 11.0), (1, 5, 10.5), (1, 55, 11.5)]:
        plugin.layers.write_pick(
            Pick(
                line_key=keys[line],
                trace=trace,
                time_ns=time_ns,
                distance_m=None,
                depth_m=None,
                velocity_m_ns=None,
                stack_json="",
                note="",
                created="2026-11-13T00:00:00+00:00",
                zero_ns=None,
            )
        )
    plugin.pick_fids = sorted(
        {f.id() for f in plugin.layers.layers["picks"].dataProvider().getFeatures()} - before
    )
    try:
        yield plugin
    finally:
        plugin.unload()
        QgsProject.instance().clear()
        QgsSettings().setValue("nsgeo/slicesDockTabified", False)
        QgsSettings().setValue("nsgeo/surfacesDockTabified", False)


@pytest.fixture(autouse=True)
def _fold_settings(tmp_path, monkeypatch):
    """Fold state never reaches a real QGIS settings file (#157 item 6)."""
    from nsgeo_qgis.ui import folds
    from qgis.PyQt.QtCore import QSettings

    store = QSettings(str(tmp_path / "folds.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(folds, "fold_settings", lambda: store)


@pytest.fixture(autouse=True)
def _profile_settings(tmp_path, monkeypatch):
    """The Profile panel's remembered choices never reach a real QGIS settings file."""
    from nsgeo_qgis.ui import profile_dock
    from qgis.PyQt.QtCore import QSettings

    store = QSettings(str(tmp_path / "profile.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(profile_dock, "profile_settings", lambda: store)


@pytest.fixture
def slice_cuts(_profile_settings):
    """Cuts read the slice cube, not the default lines (#215): for tests about cube cuts.
    Remembered as the Profile panel's *Section from*, which the plugin applies on open."""
    from nsgeo_qgis.ui import profile_dock

    profile_dock.profile_settings().setValue(profile_dock.CUT_MODE_KEY, "slice")


@pytest.fixture(autouse=True)
def _add_data_mode_memory(qgis_app):
    """The Add data dialog remembers its mode in QgsSettings and every import a
    test runs writes it: start each test with nothing remembered (a value a
    killed run left behind must not steer the next one), and put the value
    back after."""
    from nsgeo_qgis.ui.add_data_dialog import MODE_KEY
    from qgis.core import QgsSettings

    settings = QgsSettings()
    before = settings.value(MODE_KEY, None)
    settings.remove(MODE_KEY)
    yield
    if before is None:
        settings.remove(MODE_KEY)
    else:
        settings.setValue(MODE_KEY, before)


@pytest.fixture(autouse=True)
def _slice_previews_in_tmp(tmp_path, monkeypatch):
    """The Slices preview folders never reach the real cache folder (R19)."""
    from nsgeo_qgis import slice_layer

    monkeypatch.setattr(slice_layer, "cache_root", lambda: tmp_path / "cache" / "nsgeo")
    monkeypatch.setattr(slice_layer, "_swept", False)


@pytest.fixture(autouse=True)
def _no_layer_outlives_its_test(qgis_app):
    """Fail the test that leaves a layer in the project (#270).

    A layer left in `QgsProject.instance()` steers every later test that
    reads the project: a plugin test that never unloaded left its `grids`
    layer behind, a Grid dialog several files later opened with that layer
    current in its layer list, and the test failed only in some file orders.
    Being autouse, this fixture is set up before the test's own function-scoped
    fixtures and torn down after them, so it sees the project once they have
    cleaned up. A wider-scoped fixture must not add layers to the project: it
    would be torn down after this check, which would blame the test.
    It removes what it finds, so the leak stops at the test that made it.
    """
    from qgis.core import QgsProject

    project = QgsProject.instance()
    before = set(project.mapLayers())
    yield
    left = {i: layer for i, layer in project.mapLayers().items() if i not in before}
    if left:
        names = sorted(layer.name() for layer in left.values())
        project.removeMapLayers(list(left))
        pytest.fail(f"layers left in the project after the test: {names}")


@pytest.fixture
def make_site():
    """SiteEngines for one test, disposed (after any preparation ends) on teardown."""
    from nsgeo_qgis.site_engine import SiteEngine

    made: list[SiteEngine] = []

    def make(session, **kwargs) -> SiteEngine:
        engine = SiteEngine(session, **kwargs)
        made.append(engine)
        return engine

    yield make
    for engine in made:
        engine.wait_until_idle(20_000)
        engine.dispose()


@pytest.fixture
def shown(qgis_app):
    """`show(dialog)`: a velocity dialog shown at a fixed size, so real clicks
    land on real cell geometry; hidden and deleted after the test."""
    from qgis.PyQt.QtWidgets import QApplication

    dialogs = []

    def show(dialog):
        dialogs.append(dialog)
        dialog.resize(800, 500)
        dialog.show()
        QApplication.processEvents()
        return dialog

    yield show
    for dialog in dialogs:
        dialog.hide()
        dialog.deleteLater()
    QApplication.processEvents()


@pytest.fixture(autouse=True)
def _fill_budget_from_env(monkeypatch):
    """`NSGEO_FILL_BUDGET_S` replaces the fill's wait on the GUI thread for the
    run (#236): at a tiny budget such as 0.0001 every fill goes to the worker,
    as it would on a runner many times slower than CI. A test that waits for
    what it checks passes either way; one that assumes a quick fill draws in the
    tick that asked for it fails. Unset, the budget is the plugin's own."""
    budget = os.environ.get("NSGEO_FILL_BUDGET_S")
    if budget:
        from nsgeo_qgis.ui import fill_flow

        monkeypatch.setattr(fill_flow, "FILL_BUDGET_S", float(budget))


def pytest_terminal_summary(terminalreporter):
    """The slow-fill fixtures' calibration, when this run made one (#236):
    each run's build times against the reference machine's, so the fixtures'
    margins rest on every CI run rather than one observation."""
    fill_flow_tests = sys.modules.get("test_plugin_fill_flow")
    lines = fill_flow_tests.calibration_report() if fill_flow_tests is not None else []
    if lines:
        terminalreporter.write_sep("-", "slow-fill calibration")
        for line in lines:
            terminalreporter.write_line(line)
