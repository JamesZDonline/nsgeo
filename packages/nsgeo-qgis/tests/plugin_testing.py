"""Helpers shared by both plugin test tiers. Imported as `plugin_testing`."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import shutil
import threading
import time
import types
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from tests.real_data import CAMPUS_LINES

if TYPE_CHECKING:
    from nsgeo_qgis.session import SiteSession

CORE_DIR = Path(__file__).resolve().parent.parent.parent / "nsgeo-core"
LOCAL_DATA = CORE_DIR / "tests" / "data" / "local"
#: The ten campus lines only. The other surveys under tests/data/local reuse
#: their file names (#141); each has its own list in the core's real_data.py.
REAL_DZT = CAMPUS_LINES

GRID = Grid("Grid A", (0.0, 0.0), 0.0, 3.0, 12.0, "EPSG:32616", 0.5)
STEPS_ZERO = [
    {"step": "time_zero", "params": {}, "enabled": True},
    {"step": "dewow", "params": {}, "enabled": True},
    {"step": "background_mean", "params": {}, "enabled": True},
]
STEPS_RADAR = STEPS_ZERO[1:]


def forbid(
    monkeypatch: pytest.MonkeyPatch, cls: type, name: str, reason: str = "unexpected modal"
) -> None:
    """Make `cls.name` raise an AssertionError for the rest of the test.

    The QGIS tier's `_no_unhandled_modals` guard (`tests/qgis/conftest.py`)
    forbids each blocking call with this. Only `exec_` may be missing, as
    PyQt6 has none; any other missing name is a misspelled entry, which
    would forbid nothing, so it is an error (#54).
    """
    if not hasattr(cls, name):
        if name == "exec_":
            return
        raise AssertionError(f"{cls.__name__} has no {name!r}: this guard would forbid nothing")

    def _raise(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"{reason}: {cls.__name__}.{name}{args!r}")

    monkeypatch.setattr(cls, name, staticmethod(_raise))


class Dock:
    """What the exporter reads from the Slices dock: two engines and the transform combo."""

    def __init__(self, session):
        from nsgeo_qgis.slices_engine import SliceEngine

        self.engine = SliceEngine(session)
        self.site_engine = SliceEngine(session)
        self.transform_combo = types.SimpleNamespace(value=lambda: "amp_square")
        self.registered: list = []
        self.foreign_preparing = False

    @contextlib.contextmanager
    def foreign_preparation(self, engine):
        self.registered.append(engine)
        try:
            yield
        finally:
            self.registered.remove(engine)

    def dispose(self):
        self.engine.dispose()
        self.site_engine.dispose()


needs_real_data = pytest.mark.skipif(not REAL_DZT, reason="no real DZT files in tests/data/local")


def synthetic_dzt(folder: Path, name: str, n_traces: int = 60, n_samples: int = 512, **kw) -> Path:
    """A small synthetic DZT with a visible pattern, written into `folder`."""
    from tests.synthetic import write_dzt

    folder.mkdir(parents=True, exist_ok=True)
    # crc32, not hash(): str hashing is salted per-process (PYTHONHASHSEED),
    # so the same `name` would otherwise seed different data every run.
    rng = np.random.default_rng(zlib.crc32(name.encode()))
    data = (rng.normal(size=(n_samples, n_traces)) * 1e6).astype(np.int32)
    data[40:44, :] = 5_000_000  # a flat band, so background removal has something to remove
    path = folder / name
    write_dzt(path, data, **kw)
    return path


def synthetic_dt1(folder: Path, name: str, n_traces: int = 60, n_samples: int = 500, **kw) -> Path:
    """A small synthetic Sensors & Software DT1 (and its .HD) with a visible pattern.

    `kw` goes to the core's `tests.dt1_data.write_dt1` (step, window_ns,
    timezero_point, survey_mode, ...)."""
    from tests.dt1_data import write_dt1

    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(zlib.crc32(name.encode()))
    data = (rng.normal(size=(n_samples, n_traces)) * 3000).clip(-32768, 32767).astype(np.int16)
    data[40:44, :] = 20_000  # a flat band, as synthetic_dzt has
    kw.setdefault("window_ns", 100.0)  # 0.2 ns a sample at the default 500 samples
    return write_dt1(folder / name, data, **kw)


def synthetic_mala(folder: Path, name: str, n_traces: int = 60, n_samples: int = 500, **kw) -> Path:
    """A small synthetic MALÅ .rd3 or .rd7 (and its .rad) with a visible pattern.

    `kw` goes to the core's `tests.mala_data.write_mala` (frequency, interval,
    distance_flag, ...)."""
    from tests.mala_data import write_mala

    folder.mkdir(parents=True, exist_ok=True)
    data = _mala_pattern(name, n_samples, n_traces)
    if Path(name).suffix.lower() == ".rd3":
        data = data >> 16
    kw.setdefault("frequency", 5000.0)  # 0.2 ns a sample
    return write_mala(folder / name, data, **kw)


def synthetic_mala_pair(
    folder: Path, stem: str, n_traces: int = 60, n_samples: int = 500, **kw
) -> tuple[Path, Path]:
    """A synthetic MALÅ line written as both files: (`.rd7`, `.rd3`), one `.rad`."""
    from tests.mala_data import write_mala_pair

    folder.mkdir(parents=True, exist_ok=True)
    kw.setdefault("frequency", 5000.0)
    return write_mala_pair(folder / stem, _mala_pattern(stem, n_samples, n_traces), **kw)


def synthetic_segy(folder: Path, name: str, n_traces: int = 60, n_samples: int = 500, **kw) -> Path:
    """A small synthetic RadExplorer SEG-Y with a visible float pattern.

    `kw` goes to the core's `tests.segy_data.write_segy` (statics_ns, x_mm,
    delay_ps, text, ...). The pattern holds no exact zero, so a static shift
    written with `statics_ns` is undone exactly."""
    from tests.segy_data import write_segy

    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(zlib.crc32(Path(name).stem.encode()))
    data = rng.normal(size=(n_samples, n_traces))
    data = np.where(data == 0, 1e-3, data)
    data[40:44, :] = 6.0  # a flat band, as synthetic_dzt has
    return write_segy(folder / name, data.astype(np.float32), **kw)


def _mala_pattern(name: str, n_samples: int, n_traces: int) -> np.ndarray:
    rng = np.random.default_rng(zlib.crc32(Path(name).stem.encode()))
    data = (rng.normal(size=(n_samples, n_traces)) * 3000).clip(-32768, 32767)
    data[40:44, :] = 20_000  # a flat band, as synthetic_dzt has
    return data.astype(np.int32) << 16


_SYNTHETIC_METRES: dict[int, np.ndarray] = {}
_HYPERBOLA_FITS: dict[tuple, Any] = {}


def synthetic_metres(n_traces: int = 60) -> np.ndarray:
    """The measuring axis of a `synthetic_dzt` line placed on a grid: the wheel,
    exactly as `Line.measuring_axis()` gives it, so a fit measured on it
    measures the same on any such line."""
    if n_traces not in _SYNTHETIC_METRES:
        import tempfile

        from nsgeo.geometry.placement import GridPlacement
        from nsgeo.model.survey import Line

        with tempfile.TemporaryDirectory() as folder:
            path = synthetic_dzt(Path(folder), "FILE__001.DZT", n_traces=n_traces)
            line = Line.open(path, GridPlacement("A", "y", 0.0, 0.0))
            _SYNTHETIC_METRES[n_traces] = line.measuring_axis().metres.copy()
    return _SYNTHETIC_METRES[n_traces].copy()


def hyperbola_stored_fit(
    metres: Any,
    t0_ns: float,
    v_m_ns: float,
    sigma_m_ns: float,
    *,
    apex: int = 30,
    n: int = 4,
    spread: int = 6,
    fitted_at: str = "2026-10-23T00:00:00+00:00",
) -> Any:
    """A saved fit whose clicked points are real: `n` points on a hyperbola
    with its apex at trace `apex` (clicked first, then `spread` traces out
    either side in turn), measured on `metres` from a zero of 0 ns, nudged by
    a fixed wiggle so the fit has a σ. The hyperbola and the wiggle's size are
    solved for so that measuring the points again (`fit_at_zero`) gives
    `t0_ns`, `v_m_ns` and `sigma_m_ns` to within rounding; the fit returned
    holds exactly those measured numbers, so on the same axis and zero it
    measures as it was saved. Its rms is whatever the points give."""
    import nsgeo.geometry  # noqa: F401 -- nsgeo.velocity_fit cannot be imported first
    from nsgeo.velocity_fit import StoredFit, fit_at_zero

    metres = np.asarray(metres, dtype=float)
    # Solving takes a fraction of a second, and the tests ask for the same fits often.
    cache_key = (metres.tobytes(), t0_ns, v_m_ns, sigma_m_ns, apex, n, spread, fitted_at)
    if cache_key in _HYPERBOLA_FITS:
        return _HYPERBOLA_FITS[cache_key]
    offsets = [0] + [side * k for k in range(1, n) for side in (1, -1)][: n - 1]
    traces = [apex + o * spread for o in offsets]
    dx = metres[traces] - metres[apex]
    # A fixed wiggle, less what the fit absorbs (t0, curvature, the apex).
    absorbed = np.column_stack([np.ones(n), dx**2, dx])
    wiggle = np.array([(-1.0) ** i * (1.0 + 0.37 * i) for i in range(n)])
    wiggle -= absorbed @ np.linalg.lstsq(absorbed, wiggle, rcond=None)[0]
    wiggle /= np.linalg.norm(wiggle) or 1.0
    target = np.array([t0_ns, v_m_ns, sigma_m_ns])

    def measured(p: np.ndarray) -> Any:
        t0, v, size = p
        t = np.sqrt(t0**2 + (4.0 / v**2) * dx**2) + size * wiggle
        points = tuple((tr, float(ti)) for tr, ti in zip(traces, t, strict=True))
        return fit_at_zero(StoredFit(t0, v, 0.0, 0.0, apex, points, fitted_at), metres, 0.0)

    def miss(p: np.ndarray) -> np.ndarray:
        f = measured(p)
        return np.array([f.t0_ns, f.v_m_ns, f.v_stderr_m_ns]) - target

    p = np.array([t0_ns, v_m_ns, 0.0])
    if sigma_m_ns > 0:
        p[2] = 0.01 * sigma_m_ns / measured(np.array([t0_ns, v_m_ns, 0.01])).v_stderr_m_ns
    for _ in range(30):  # Newton's method; a few steps reach rounding
        r = miss(p)
        if np.all(np.abs(r) <= 1e-13 * np.maximum(1.0, np.abs(target))):
            break
        jac = np.empty((3, 3))
        for k in range(3):
            step = np.zeros(3)
            step[k] = 1e-7 * max(abs(p[k]), 1e-6)
            jac[:, k] = (miss(p + step) - r) / step[k]
        if sigma_m_ns == 0:  # points on the curve: only t0 and v to solve
            jac[:, 2] = 0.0
            jac[2, :] = 0.0
            jac[2, 2] = 1.0
            r[2] = 0.0
        p = p - np.linalg.solve(jac, r)
    else:
        raise AssertionError(f"no points measure as t0 {t0_ns}, v {v_m_ns}, σ {sigma_m_ns}")
    _HYPERBOLA_FITS[cache_key] = measured(p)
    return _HYPERBOLA_FITS[cache_key]


def synthetic_grad601(
    folder: Path,
    name: str,
    rows: int = 8,
    readings: int = 32,
    value: float = 5.0,
    missing: tuple[tuple[int, int, int], ...] = (),
) -> Path:
    """A small Grad601 file written into `folder`: tab-separated, 2 decimals, CRLF.

    Each row ramps by 0.1 per reading from `value`; `missing` holds
    `(row, col0, n)` runs of zeros (the download's no-data marker)."""
    folder.mkdir(parents=True, exist_ok=True)
    values = value + 0.1 * np.arange(readings)[None, :] + np.zeros((rows, 1))
    for row, col0, n in missing:
        values[row, col0 : col0 + n] = 0.0
    lines = ["\t".join(f"{v:.2f}" for v in r) for r in values]
    path = folder / name
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def staggered_grad601(
    folder: Path,
    name: str,
    grid: Grid,
    setup: Any,
    stagger: float,
    field: Callable[[float, np.ndarray], np.ndarray],
) -> Path:
    """A Grad601 file of `grid` walked as `setup` says, whose traverses record `field`
    (offset, along) a `stagger` away along their travel: each traverse placed at destagger
    0 reads 20 + field(offset, along + d * stagger), d its direction, so Measure should
    find `stagger`. Rows are stored as the file stores them (reversed where walked back
    and flipped). The 20 nT background keeps runs of 0.00 from being read as missing."""
    from nsgeo.mag import traverses

    along_m = grid.size_y if setup.axis == "y" else grid.size_x
    across_m = grid.size_x if setup.axis == "y" else grid.size_y
    rows = int(math.floor((across_m - setup.first_offset_m) / setup.spacing_m + 1e-9)) + 1
    readings = int(round(along_m * setup.readings_per_metre))
    values = np.zeros((rows, readings))
    for t in traverses(setup, grid, rows, readings):
        p = t.placement
        along = p.along(readings, setup.readings_per_metre)
        walked = 20.0 + field(p.offset, along + p.direction * stagger)
        values[t.row] = walked[::-1] if t.reversed else walked
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(f"{v:.2f}" for v in r) for r in values]
    path = folder / name
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def apply_fit(session: Any, key: str, fit_id: str, applied_at: str | None = None) -> Any:
    """Set line `key`'s velocity from its stored fit `fit_id`, with a
    one-member record of it: what the strip's Apply to line does after Save
    fit. Returns the record."""
    from nsgeo.velocity import VelocityModel
    from nsgeo_qgis.velocity_records import fit_record

    fit = session.line_for_key(key).velocity_fits[fit_id]
    record = fit_record(session, [(key, fit_id, fit)], applied_at=applied_at)
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(fit.v_m_ns), record)
    return record


def override_every_line(session: Any, velocity: float = 0.12) -> None:
    """The hazard input of grid velocity spec 10: every line, so the grid's
    first line in survey order and the first prepared line too, carries an
    override unlike the grid's velocity, which no slice may use."""
    from nsgeo.velocity import VelocityModel

    session.line_velocity.set_lines_velocity(session.keys(), VelocityModel.constant(velocity))


def send_move_while_pressed(widget: Any, local_pos: Any, held_button: Any = None) -> None:
    """A mouse move sent *while a button is logically held* (between a
    `QTest.mousePress` and the matching `mouseRelease`) is not reliably
    delivered by `QTest.mouseMove` -- confirmed directly in this
    environment (offscreen QPA): the identical `QTest.mousePress(...)` +
    `QTest.mouseMove(...)` sequence a naive drag test would use never
    invokes `mouseMoveEvent` at all while a button is still down, though
    the exact same `QTest.mouseMove` call works fine with no button held.
    Building and sending the `QMouseEvent` directly bypasses `QTest`'s
    cursor-warp-based simulation and reaches the widget's real
    `mouseMoveEvent` every time, which is what a genuine OS-level drag
    actually delivers.

    Used by both `test_plugin_profile_view.py` (a drag-select) and
    `test_plugin_gain_strip.py` (a control-point drag) -- kept here, not
    duplicated in each, so the one subtle Qt workaround both rely on
    cannot drift between two copies. Qt-only imports are local to this
    function (not at module level): this module is also imported by the
    pure tier's `test_pure_lookup.py`, which runs with no QGIS/PyQt
    installed at all.

    `held_button` defaults to the left button; a Qt enum member cannot be
    a module-level-evaluated default (it would need `qgis.PyQt` imported
    at module level, which the pure tier cannot do), so `None` is resolved
    to it inside the function instead.
    """
    from qgis.PyQt.QtCore import QEvent, QPointF, Qt
    from qgis.PyQt.QtGui import QMouseEvent
    from qgis.PyQt.QtWidgets import QApplication

    button = held_button if held_button is not None else Qt.MouseButton.LeftButton
    local = QPointF(local_pos)
    glob = QPointF(widget.mapToGlobal(local_pos))
    ev = QMouseEvent(
        QEvent.Type.MouseMove,
        local,
        glob,
        Qt.MouseButton.NoButton,
        button,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, ev)


def send_hover(widget: Any, local_pos: Any) -> None:
    """A buttonless mouse move, sent directly as a `QMouseEvent`.

    `QTest.mouseMove` keeps cursor state that, on Qt 6, leaks across test
    files and can swallow a later hover (spec M9 3.2c); this reaches the
    widget's `mouseMoveEvent` every time. Qt imports are local, as above.
    """
    from qgis.PyQt.QtCore import Qt

    send_move_while_pressed(widget, local_pos, held_button=Qt.MouseButton.NoButton)


def click_table_cell(table: Any, row: int, column: int, *, right_edge: bool = False) -> None:
    """A real left click in a table cell, at its centre or (`right_edge`) one
    pixel in from its right edge: in a checkable cell, off the check box. The
    table must be shown, so its cells have their real geometry."""
    from qgis.PyQt.QtCore import QPoint, Qt
    from qgis.PyQt.QtTest import QTest

    rect = table.visualRect(table.model().index(row, column))
    x = rect.right() - 1 if right_edge else rect.center().x()
    QTest.mouseClick(
        table.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(x, rect.center().y()),
    )


def click_header_section(header: Any, section: int) -> None:
    """A real left click in the middle of a shown header's section."""
    from qgis.PyQt.QtCore import QPoint, Qt
    from qgis.PyQt.QtTest import QTest

    x = header.sectionViewportPosition(section) + header.sectionSize(section) // 2
    QTest.mouseClick(
        header.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(x, header.height() // 2),
    )


def connect_message_log(slot: Callable[[str, str, int], None]) -> Callable[[], None]:
    """Connect `slot(message, tag, int(level))` to the app's `QgsMessageLog`.

    QGIS 4 dropped the three-argument `messageReceived` for
    `messageReceivedWithFormat` (which adds a text-format argument, dropped
    here); QGIS 3 only has `messageReceived`. Returns the matching
    disconnect.
    """
    from qgis.core import QgsApplication

    log = QgsApplication.messageLog()

    def _on_message(msg: str, tag: str, level: Any, *_format: Any) -> None:
        slot(msg, tag, int(level))

    if hasattr(log, "messageReceivedWithFormat"):
        signal = log.messageReceivedWithFormat
    else:
        signal = log.messageReceived
    signal.connect(_on_message)
    return lambda: signal.disconnect(_on_message)


def send_double_click(widget: Any, local_pos: Any, button: Any = None) -> None:
    """`QTest.mouseDClick` is not just unreliable the way plain
    `QTest.mouseMove` is (see `send_move_while_pressed` above) -- verified
    directly, it corrupts state in this offscreen-QPA environment that
    outlives both the widget and the test: a `QTest.mouseDClick` call in
    one test reproducibly blocked a plain, buttonless `QTest.mouseMove` on
    a *different* widget in the *next* test, in a different file, with
    `mouseMoveEvent` silently never firing; neither `hide()`/
    `deleteLater()` on the first widget nor a forced extra
    `QMouseEvent(MouseButtonRelease, ...)` afterwards cleared it (see
    `tests/qgis/conftest.py`'s `_no_unhandled_modals`, which forbids
    `QTest.mouseDClick` in this tier entirely and points here instead).

    Replacing `QTest.mouseDClick` with the same four events a real
    double-click actually delivers (press, release, dblclick, release --
    Qt turns the second physical press into a `MouseButtonDblClick`, not a
    second `MouseButtonPress`), sent directly via `QApplication.sendEvent`
    the same way `send_move_while_pressed` bypasses `QTest`, reaches
    `mouseDoubleClickEvent` correctly and was confirmed, in the same
    minimal reproduction, to leave no such trace behind.
    """
    from qgis.PyQt.QtCore import QEvent, QPointF, Qt
    from qgis.PyQt.QtGui import QMouseEvent
    from qgis.PyQt.QtWidgets import QApplication

    btn = button if button is not None else Qt.MouseButton.LeftButton
    local = QPointF(local_pos)
    glob = QPointF(widget.mapToGlobal(local_pos))

    def send(typ: QEvent.Type, buttons: Qt.MouseButton) -> None:
        QApplication.sendEvent(
            widget,
            QMouseEvent(typ, local, glob, btn, buttons, Qt.KeyboardModifier.NoModifier),
        )

    send(QEvent.Type.MouseButtonPress, btn)
    send(QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)
    send(QEvent.Type.MouseButtonDblClick, btn)
    send(QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)


class LoadCounter:
    """`Line.load`, counted -- and optionally slowed -- under a lock.

    M11's `test_two_different_choices_back_to_back_never_run_concurrently`
    pattern: the sleep widens the few milliseconds a real read holds a
    worker thread into a window long enough that a counter under a lock
    catches two preparations overlapping deterministically, which is
    stronger evidence than timing and safer than waiting for a segfault.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, delay: float = 0.0) -> None:
        from nsgeo.model.survey import Line

        self.delay = delay
        self.calls = 0
        self.concurrent = 0
        self.max_concurrent = 0
        lock = threading.Lock()
        real_load = Line.load

        def load(line: Line) -> list:
            with lock:
                self.calls += 1
                self.concurrent += 1
                self.max_concurrent = max(self.max_concurrent, self.concurrent)
            try:
                if self.delay:
                    time.sleep(self.delay)
                return real_load(line)
            finally:
                with lock:
                    self.concurrent -= 1

        monkeypatch.setattr(Line, "load", load)


def spin_until(predicate, timeout_ms: int = 20_000) -> bool:
    """Run the event loop until `predicate()` holds, or time out. qgis tier only."""
    from qgis.PyQt.QtCore import QCoreApplication, QEventLoop

    deadline = time.monotonic() + timeout_ms / 1000.0
    while not predicate():
        if time.monotonic() > deadline:
            return False
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5)
        time.sleep(0.002)
    return True


def wait_for_site(site: Any, timeout_ms: int = 60_000) -> None:
    """Wait for a SiteEngine to go idle; on timeout fail with what holds it (#166)."""
    if not site.wait_until_idle(timeout_ms):
        raise AssertionError(
            f"the site did not finish preparing in {timeout_ms} ms\n{site.busy_report()}"
        )


# ---- driving a map tool (#63) -------------------------------------------------


def map_pixel(canvas: Any, x: float, y: float) -> Any:
    """The canvas pixel (a QPoint) showing map point (x, y), in the canvas CRS."""
    from qgis.core import QgsPointXY
    from qgis.PyQt.QtCore import QPoint

    p = canvas.getCoordinateTransform().transform(QgsPointXY(x, y))
    return QPoint(round(p.x()), round(p.y()))


def send_map_mouse(tool: Any, kind: str, at: Any, button: Any = None) -> Any:
    """Drive a QgsMapTool the way its canvas does, and return the event.

    `kind` is "move" or "release"; `at` is a pixel (a QPoint) or a map point
    as an (x, y) pair in the canvas CRS. The QgsMapMouseEvent is built at
    that pixel, so its map point is the canvas's own reading of the pixel,
    and handed straight to the tool's `canvasMoveEvent`/`canvasReleaseEvent`
    (spec plan, "Shared test geometry"). A release defaults to the left
    button. Qt imports are local: the pure tier imports this module too.
    """
    from qgis.gui import QgsMapMouseEvent
    from qgis.PyQt.QtCore import QEvent, QPoint, Qt

    canvas = tool.canvas()
    pixel = at if isinstance(at, QPoint) else map_pixel(canvas, *at)
    if kind == "move":
        event = QgsMapMouseEvent(canvas, QEvent.Type.MouseMove, pixel, Qt.MouseButton.NoButton)
        tool.canvasMoveEvent(event)
    elif kind == "release":
        btn = button if button is not None else Qt.MouseButton.LeftButton
        event = QgsMapMouseEvent(canvas, QEvent.Type.MouseButtonRelease, pixel, btn)
        tool.canvasReleaseEvent(event)
    else:
        raise ValueError(f"kind must be 'move' or 'release', not {kind!r}")
    return event


def send_map_key(tool: Any, key: Any) -> Any:
    """A key press handed straight to a map tool's `keyPressEvent`; returns the
    event. QgsMapCanvas hands a key press over already *accepted* (see
    pick_tool.py's module docstring), so this does too."""
    from qgis.PyQt.QtCore import QEvent, Qt
    from qgis.PyQt.QtGui import QKeyEvent

    event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    event.accept()
    tool.keyPressEvent(event)
    return event


def named_layer(kind: str, name: str, features: dict[str, Any], crs: str = "EPSG:32616") -> Any:
    """A memory layer with a `name` field shown as its display expression.

    `kind` is "Point" or "Polygon"; `features` maps each feature's name to
    an (x, y) pair for a point or a list of (x, y) ring vertices for a
    polygon. Features are added in the dict's order.
    """
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    layer = QgsVectorLayer(f"{kind}?crs={crs}&field=name:string", name, "memory")
    made = []
    for label, shape in features.items():
        f = QgsFeature(layer.fields())
        f.setAttribute("name", label)
        if kind == "Point":
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*shape)))
        else:
            f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(*p) for p in shape]]))
        made.append(f)
    layer.dataProvider().addFeatures(made)
    layer.setDisplayExpression('"name"')
    return layer


def feature_id(layer: Any, name: str) -> int:
    """The id of `layer`'s feature called `name`."""
    return next(f.id() for f in layer.getFeatures() if f["name"] == name)


def drag_in_layers_panel(project: Any, node: Any, parent: Any, row: int) -> None:
    """Move layer-tree `node` to `row` of `parent` the way a drag in the
    Layers panel does. That is not a move: QgsLayerTreeModel serialises the
    node, builds a NEW one at the drop and deletes the original, so a Python
    reference to the old node is left dangling."""
    from qgis.core import QgsLayerTreeModel
    from qgis.PyQt.QtCore import Qt

    model = QgsLayerTreeModel(project.layerTreeRoot())
    model.setFlag(QgsLayerTreeModel.Flag.AllowNodeReorder)
    source = node.parent()
    source_row = next(i for i, child in enumerate(source.children()) if child is node)
    source_index = model.node2index(source)
    mime = model.mimeData([model.node2index(node)])
    assert model.dropMimeData(mime, Qt.DropAction.MoveAction, row, 0, model.node2index(parent))
    if source is parent and row <= source_row:
        source_row += 1  # the copy went in above the original
    assert model.removeRows(source_row, 1, source_index)


class LayoutProbe:
    """What a refine state change must not move (walkthrough round 1, W1): the
    dock's scrolled content height and the depth slider's place inside it.

    `sample()` pumps events first, so a layout that settles a pass later is
    seen settled; it returns `(content height, slider y in the content, slider
    height)`. `record(label)` keeps the sample with the indicator's text."""

    def __init__(self, dock: Any) -> None:
        from qgis.PyQt.QtWidgets import QScrollArea

        self.dock = dock
        self.scroll = dock.findChild(QScrollArea)
        assert self.scroll is not None
        # A dock in a main window that was never shown never lays out: its
        # samples would not move whatever the code does.
        assert dock.isVisible(), "show the dock (float it) before probing its layout"
        self.seen: list[tuple[str, tuple[int, int, int]]] = []

    def sample(self) -> tuple[int, int, int]:
        from qgis.PyQt.QtCore import QCoreApplication, QPoint

        QCoreApplication.processEvents()
        content = self.scroll.widget()
        slider = self.dock.slice_slider
        return (
            content.height(),
            slider.mapTo(content, QPoint(0, 0)).y(),
            slider.height(),
        )

    def assert_indicator_shares_the_readouts_row(self) -> None:
        """The refine indicator stands on the depth readout's row (round 2,
        K2): the same y inside the content, and side by side, not stacked."""
        from qgis.PyQt.QtCore import QPoint

        content = self.scroll.widget()
        readout = self.dock.readout.mapTo(content, QPoint(0, 0))
        indicator = self.dock.refine_label.mapTo(content, QPoint(0, 0))
        assert self.dock.refine_label.parentWidget() is self.dock.readout.parentWidget()
        assert (
            abs(
                readout.y()
                + self.dock.readout.height() // 2
                - indicator.y()
                - self.dock.refine_label.height() // 2
            )
            <= 2
        )
        assert indicator.x() >= readout.x() + self.dock.readout.width() - 1

    def settle(self, timeout_s: float = 5.0) -> tuple[int, int, int]:
        """Sample until two consecutive samples agree: Qt 6.10 lays a new
        window out a pass late, so the first samples can still be moving."""
        deadline = time.monotonic() + timeout_s
        last = self.sample()
        while time.monotonic() < deadline:
            time.sleep(0.02)
            now = self.sample()
            if now == last:
                return now
            last = now
        raise AssertionError("the layout did not settle")

    def record(self) -> tuple[int, int, int]:
        sample = self.sample()
        self.seen.append((self.dock.refine_label.text(), sample))
        return sample


#: The narrow dock width the layout tests probe: narrower than any panel's
#: content, so the dock scrolls sideways and the old status line wrapped.
NARROW_DOCK_PX = 260
#: How far past the content's minimum width the wide probe goes: enough to clear
#: the dock's and scroll area's margins (14 px here), close enough that the old
#: status line still wrapped there.
WIDE_DOCK_MARGIN_PX = 45


def layout_width(dock: Any, which: str) -> int:
    """The dock width for a layout probe, `"narrow"` or `"wide"`.

    The wide width follows the content's own minimum: fonts differ between
    machines, and the QGIS 3.44 CI image's minimum is 520 px where this
    machine's is 475, so a fixed 520 px gave the same layout as 260 there."""
    from qgis.PyQt.QtWidgets import QScrollArea

    if which == "narrow":
        return NARROW_DOCK_PX
    scroll = dock.findChild(QScrollArea)
    return scroll.widget().minimumSizeHint().width() + WIDE_DOCK_MARGIN_PX


def slow_jobs(monkeypatch: Any, engine: Any, names: tuple[str, ...], pause: float = 0.04) -> None:
    """Make every solve job `engine`'s `names` methods hand out take `pause`
    seconds longer, so each phase of a refine lasts long enough to be sampled."""

    def slowed(job: Any) -> Any:
        run = job.run

        def slow_run(should_stop: Any) -> Any:
            time.sleep(pause)
            return run(should_stop)

        job.run = slow_run
        return job

    for name in names:
        real = getattr(engine, name)

        def wrapper(*args: Any, __real: Any = real, **kwargs: Any) -> Any:
            out = __real(*args, **kwargs)
            if out is None:
                return None
            if isinstance(out, list):
                return [slowed(j) for j in out]
            return slowed(out)

        monkeypatch.setattr(engine, name, wrapper)


SUNNYSIDE = LOCAL_DATA / "sunnyside.nsgeo.json"
needs_sunnyside = pytest.mark.skipif(
    not SUNNYSIDE.exists(), reason="no Sunnyside survey in tests/data/local"
)

#: The M16 walkthrough site: a hand-fitted survey whose Grid1 has 40 lines and a float-tail
#: Slices cell. Opening a copy migrates it in memory; the original is never written.
WALK_SITE = LOCAL_DATA / "hand-fits" / "site-2.nsgeo.json"


def _walk_site_ready() -> bool:
    if not WALK_SITE.exists():
        return False
    try:
        doc = json.loads(WALK_SITE.read_text())
        first = next(
            line["path"]
            for line in doc["lines"]
            if (line.get("placement") or {}).get("grid_id") == "Grid1"
        )
        return Path(first).exists()
    except (OSError, ValueError, KeyError, StopIteration):
        return False


needs_walk_site = pytest.mark.skipif(
    not _walk_site_ready(), reason="no M16 walkthrough site in tests/data/local"
)


def open_walk_site(tmp_path: Path, *, edit: Callable[[dict], None] | None = None) -> SiteSession:
    """A `SiteSession` on a copy of the walkthrough site, in `tmp_path / "walk site"`.
    `edit(doc)` may change the copy's json first."""
    from nsgeo_qgis.session import SiteSession

    folder = Path(tmp_path) / "walk site"
    folder.mkdir()
    copy = folder / "survey.nsgeo.json"
    shutil.copyfile(WALK_SITE, copy)
    if edit is not None:
        doc = json.loads(copy.read_text())
        edit(doc)
        copy.write_text(json.dumps(doc))
    session = SiteSession()
    session.open_site(copy)
    return session


@contextlib.contextmanager
def reopened(session: Any, layers: Any) -> Any:
    """Reopen the saved site in a new session, as after quitting without Save site. Yields
    `(again, dock2, export2, reopened)`; `export2.surfaces` is `reopened`, as the plugin does."""
    from nsgeo_qgis.layers import SiteLayers
    from nsgeo_qgis.paraview_export import ParaViewExport
    from nsgeo_qgis.session import SiteSession
    from nsgeo_qgis.surfaces import Surfaces
    from qgis.core import QgsProject

    layers.detach()
    again = SiteSession()
    layers2 = SiteLayers(again, project=QgsProject.instance())
    dock2 = None
    try:
        again.open_site(session.json_path)
        dock2 = Dock(again)
        export2 = ParaViewExport(again, dock2)
        surfaces2 = Surfaces(again, layers2, export_for=lambda: export2)
        export2.surfaces = surfaces2
        yield again, dock2, export2, surfaces2
    finally:
        layers2.detach()
        if dock2 is not None:
            dock2.dispose()


# ---- the export dialog and the background export task -------------------------------


def drive_export_dialog(
    drive_dialog: Any,
    *,
    path: Any = None,
    cell: float | None = None,
    pixel: float | None = None,
    replace: bool = False,
    accept: bool = True,
) -> list[Any]:
    """Answer the next `ExportDialog.exec()` as a user would: type the path and the
    cell and pixel, press Export (and Replace when asked). Returns the dialogs shown.

    A dialog that stays refused (Export disabled, or Replace not pressed) is
    rejected, so `exec()` always returns.
    """
    from nsgeo_qgis.ui.export_dialog import ExportDialog
    from qgis.PyQt.QtWidgets import QDialog

    def driver(dialog: Any) -> None:
        if path is not None:
            dialog.path_edit.setText(str(path))
        if cell is not None:
            dialog.cell_spin.setValue(cell)
        if pixel is not None:
            dialog.pixel_spin.setValue(pixel)
        dialog.refresh_now()
        if accept:
            dialog.export_button.click()
            if replace and dialog.confirm_strip.isVisibleTo(dialog):
                dialog.replace_button.click()
        if dialog.result() != QDialog.DialogCode.Accepted:
            dialog.reject()

    return drive_dialog(ExportDialog, "exec", driver)


def wait_for_export(timeout_s: float = 60.0) -> None:
    """Pump events until no export is held (its `on_done` has then run)."""
    from nsgeo_qgis.export_task import running_export
    from qgis.PyQt.QtCore import QCoreApplication

    deadline = time.monotonic() + timeout_s
    while running_export() is not None:
        if time.monotonic() > deadline:
            raise AssertionError("the export did not finish")
        QCoreApplication.processEvents()
        time.sleep(0.005)


class ExportGate:
    """Holds the next export inside its worker thread until `release` is set.

    Replaces `export_task.run_export` by a generator that waits, polling the task's
    `should_stop` (so a cancel still lands), then carries on with the real pipeline.
    """

    def __init__(self, monkeypatch: Any) -> None:
        from nsgeo_qgis import export_task

        self.real = export_task.run_export
        self.entered = threading.Event()
        self.release = threading.Event()
        self.threads: list[str] = []
        monkeypatch.setattr(export_task, "run_export", self)

    def __call__(self, spec: Any, *, should_stop: Any, progress: Any) -> Any:
        from nsgeo_qgis.export_pipeline import ExportCancelled

        self.threads.append(threading.current_thread().name)
        self.entered.set()
        while not self.release.is_set():
            if should_stop():
                raise ExportCancelled()
            time.sleep(0.005)
        yield from self.real(spec, should_stop=should_stop, progress=progress)

    def wait_entered(self, timeout_s: float = 20.0) -> None:
        from qgis.PyQt.QtCore import QCoreApplication

        deadline = time.monotonic() + timeout_s
        while not self.entered.is_set():
            if time.monotonic() > deadline:
                raise AssertionError("the export task never started")
            QCoreApplication.processEvents()
            time.sleep(0.005)


def read_bands(path: Any) -> list[Any]:
    """Every band of a GeoTIFF as arrays, the dataset closed before anything asserts."""
    from osgeo import gdal

    ds = gdal.Open(str(path))
    try:
        return [ds.GetRasterBand(i + 1).ReadAsArray() for i in range(ds.RasterCount)]
    finally:
        ds.Close()


def assert_styled_as(layer: Any, palette: str, limit: float, unipolar: bool) -> None:
    """The layer's ramp is the plugin's own for `palette` over `limit`: the range, and the
    first and last colour stops of the named colour map."""
    from nsgeo.render import colormap

    renderer = layer.renderer()
    assert renderer.type() == "singlebandpseudocolor"
    assert renderer.classificationMax() == pytest.approx(limit)
    assert renderer.classificationMin() == pytest.approx(0.0 if unipolar else -limit)
    items = renderer.shader().rasterShaderFunction().colorRampItemList()
    lut = colormap(palette)
    assert len(items) == 256
    assert items[0].color.getRgb()[:3] == tuple(int(v) for v in lut[0])
    assert items[-1].color.getRgb()[:3] == tuple(int(v) for v in lut[255])
    assert items[0].value == pytest.approx(0.0 if unipolar else -limit)
    assert items[-1].value == pytest.approx(limit)


def synthetic_gps_dzt(
    folder: Path,
    name: str,
    track: Any,
    n_traces: int = 200,
    **kw: Any,
) -> Path:
    """A synthetic DZT with a DZG beside it. `track` is `(trace, lat, lon, quality)`
    fixes, written near the made-up place the core's `dzg_data` uses."""
    from tests.dzg_data import write_dzg

    path = synthetic_dzt(folder, name, n_traces=n_traces, **kw)
    write_dzg(path.with_suffix(".DZG"), list(track))
    return path


def synthetic_gps_mala(folder: Path, name: str, rows: Any, n_traces: int = 200, **kw: Any) -> Path:
    """A synthetic MALÅ line with a `.cor` beside it. `rows` are `(trace counted
    from 1, lat, lon, quality)`, made up; `kw` goes to `synthetic_mala`."""
    from tests.mala_data import write_cor

    path = synthetic_mala(folder, name, n_traces=n_traces, **kw)
    write_cor(path.with_suffix(".cor"), list(rows))
    return path


def synthetic_gps_segy(
    folder: Path, name: str, positions: Any, n_traces: int = 200, **kw: Any
) -> Path:
    """A synthetic SEG-Y whose traces carry `positions`, (lon, lat) per trace,
    made up; `kw` goes to `synthetic_segy`."""
    return synthetic_segy(
        folder, name, n_traces=n_traces, positions=np.asarray(positions, dtype=float), **kw
    )


CRS = "EPSG:32632"
LAT0, LON0 = 45.2, 10.5
M_PER_DEG = 6_371_000.0 * math.pi / 180.0


def fix(trace, quality=4):
    """A fix on a line walked due north at 0.1 m a trace."""
    return (trace, LAT0 + trace * 0.1 / M_PER_DEG, LON0, quality)


def gps_line(folder, name, qualities, n_traces=200, travel_shift=0.0):
    """A line at 10 traces a metre with a fix at each trace of `qualities`."""
    path = synthetic_gps_dzt(
        folder,
        name,
        [fix(t, q) for t, q in sorted(qualities.items())],
        n_traces=n_traces,
        traces_per_metre=10.0,
    )
    return open_gps(path, travel_shift=travel_shift)


def open_gps(path, crs=CRS, travel_shift=0.0, grid_id=None):
    import dataclasses

    from nsgeo.geometry import track_from_log
    from nsgeo.io import dzg_for, read_dzg
    from nsgeo.model.survey import Line
    from nsgeo_qgis.ui.gps_import_dialog import lonlat_to_xy
    from qgis.core import QgsCoordinateReferenceSystem

    log = read_dzg(dzg_for(path))
    placement = track_from_log(log, lonlat_to_xy(QgsCoordinateReferenceSystem(crs)), crs)
    placement = dataclasses.replace(placement, travel_shift=travel_shift, grid_id=grid_id)
    return Line.open(path, placement)


def walked_gps_line(folder, name, metres, *, n_traces, traces_per_metre, even=False, grid_id=None):
    """A GPS line walked due north with a fix at each trace of `metres` ({trace: metres
    north}), the GPS straight between them: a squeeze is a stretch where the fixes are
    closer than the wheel says, a carry a step where they are far further. `even` sets
    the line to Even."""
    import dataclasses

    track = [(t, LAT0 + m / M_PER_DEG, LON0, 4) for t, m in sorted(metres.items())]
    path = synthetic_gps_dzt(
        folder, name, track, n_traces=n_traces, traces_per_metre=traces_per_metre
    )
    line = open_gps(path, grid_id=grid_id)
    if even:
        line = dataclasses.replace(line, placement=dataclasses.replace(line.placement, even=True))
    return line


#: GPS lines for the velocity dialogs (#262): 120 traces at 60 a metre, walked due
#: north, with a hyperbola at trace 60 made by the wheel (t0 20 ns, 0.1 m/ns).
WALK_N = 120
WALK_TPM = 60.0
WALK_APEX = 60
_STEP = 1.0 / WALK_TPM
#: Over traces 20-100 the GPS covers 0.4 of the wheel's distance: a squeeze.
SQUEEZED_WALK = {0: 0.0, 20: 20 * _STEP, 100: 20 * _STEP + 0.4 * 80 * _STEP}
SQUEEZED_WALK[WALK_N - 1] = SQUEEZED_WALK[100] + 19 * _STEP
#: Carried 1.5 m between traces 59 and 60 (one wheel step).
CARRIED_WALK = {0: 0.0, 59: 59 * _STEP, 60: 59 * _STEP + 1.5, WALK_N - 1: 118 * _STEP + 1.5}
#: Clicks either side of the apex; on CARRIED_WALK they lie either side of the carry.
WALK_CLICKS = (WALK_APEX, 45, 75, 35, 85, 30, 90)


def fit_saved_on(
    ruler: Any, traces: Any = WALK_CLICKS, fitted_at: str = "2026-11-20T00:00:00Z"
) -> Any:
    """A fit saved before the wheel was the ruler: clicks on the wheel's
    hyperbola (`WALK_*`), its numbers measured with `ruler` (metres at each
    trace), as the profile measured them then -- the GPS for a line on True
    distance, the plain wheel for one set to Even."""
    import nsgeo.geometry  # noqa: F401 -- nsgeo.velocity_fit cannot be imported first
    from nsgeo.velocity_fit import StoredFit, fit_hyperbola

    traces = list(traces)
    wheel = (np.array(traces, dtype=float) - WALK_APEX) * _STEP
    t = np.sqrt(20.0**2 + (4.0 / 0.1**2) * wheel**2)
    x = np.asarray(ruler, dtype=float)[traces]
    fitted = fit_hyperbola(x, t, float(x[0]))
    points = tuple((tr, float(ti)) for tr, ti in zip(traces, t, strict=True))
    return StoredFit(
        fitted.t0_ns,
        fitted.v_m_ns,
        fitted.v_stderr_m_ns,
        fitted.rms_ns,
        traces[0],
        points,
        fitted_at,
    )


def wheel_event(dy: int = -120) -> Any:
    """A plain vertical wheel notch, built as it works on Qt 5 and Qt 6."""
    from qgis.PyQt.QtCore import QPoint, QPointF, Qt
    from qgis.PyQt.QtGui import QWheelEvent

    return QWheelEvent(
        QPointF(2, 2),
        QPointF(2, 2),
        QPoint(0, 0),
        QPoint(0, dy),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def carried_line(
    tmp_path,
    *,
    even=False,
    name="FILE__003.DZT",
    spin=True,
    grid_id=None,
    first=39,
    n=60,
    step=None,
):
    """A GPS line (60 traces, 10 a metre) carried from trace `first` to trace 40: 2.1 m of
    GPS for the wheel's steps, whose GPS barely moves over traces 10-25 (a spin: 0.05 m for
    15 wheel steps). Without `spin` the GPS moves 0.1 m a trace there too. With the default
    `first` of 39 the carry holds no trace; with 34 it holds traces 35-39. With `step` (metres),
    trace 41 is a fix that far past trace 40: a long step right after the carry, so the two are
    one hatch, one carry row of two windows."""
    carry, tpm = 2.1, 10.0
    s = 2.45 if spin else 3.9
    metres = {0: 0.0, 10: 1.0, 25: s - 1.4, first: s, 40: s + carry, n - 1: s + carry + 1.9}
    if step is not None:
        del metres[n - 1]
        metres[41] = s + carry + step
        metres[n - 1] = s + carry + step + 1.8
    track = [(t, LAT0 + m / M_PER_DEG, LON0, 4) for t, m in metres.items()]
    path = synthetic_gps_dzt(tmp_path / "raw", name, track, n_traces=n, traces_per_metre=tpm)
    line = open_gps(path, grid_id=grid_id)
    if even:
        line = dataclasses.replace(line, placement=dataclasses.replace(line.placement, even=True))
    return line
