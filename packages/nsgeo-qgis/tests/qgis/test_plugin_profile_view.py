from __future__ import annotations

import math
import sys

import nsgeo_qgis.ui.profile_view as profile_view_module
import numpy as np
import pytest
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.model.survey import Profile
from nsgeo.processing import Radargram
from nsgeo.render import DEFAULT_COLORMAP, PercentileClip
from nsgeo.velocity import VelocityModel
from nsgeo_qgis.render.qimage import RadargramImage, rgb_to_qimage
from nsgeo_qgis.ui.profile_view import (
    AXIS_UNITS,
    BACKGROUND,
    CAPTION_ROW,
    CURSOR_COLOUR,
    MARGIN_LEFT,
    MARGIN_RIGHT,
    MARGIN_TOP,
    NO_DATA_HATCH,
    PICK_COLOUR,
    ProfileView,
    cutoff_label,
)
from nsgeo_qgis.ui.ruler import Ruler, trace_units_at
from nsgeo_qgis.ui.trace_axis import TraceAxis
from nsgeo_qgis.ui.view_transform import ViewTransform
from plugin_testing import REAL_DZT, needs_real_data, send_hover
from plugin_testing import send_move_while_pressed as _send_move_while_pressed
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QImage, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication

VIEW_W = 696 + MARGIN_LEFT + MARGIN_RIGHT


def _rg(n_traces=200, n_samples=128):
    rng = np.random.default_rng(3)
    data = rng.normal(size=(n_samples, n_traces))
    data[20:24, :] += 8.0
    return Radargram(data=data, dt_ns=0.5, t0_ns=-4.0)


def test_rgb_to_qimage_owns_its_memory_and_matches_pixels():
    rgb = np.zeros((2, 3, 3), dtype=np.uint8)
    rgb[0, 1] = (255, 0, 0)
    img = rgb_to_qimage(rgb)
    # NOTE: `del rgb` (the brief's own probe) does NOT actually catch a
    # missing `.copy()` in this environment -- confirmed directly by
    # mutating `rgb_to_qimage` to drop `.copy()` and rerunning: the pixel
    # assertions below still passed. PyQt5's raw-buffer QImage constructor
    # evidently keeps its own reference to the buffer object passed in
    # (`rgb.data`, a memoryview), which keeps the ndarray's memory alive
    # regardless of the local name `rgb` being deleted -- so `del` alone
    # never actually exercises the "buffer freed out from under the
    # QImage" hazard this test is named for.
    #
    # Overwriting the array's bytes *in place* (`rgb[:] = ...`, no rebind)
    # is what actually distinguishes a real copy from a shared view: with
    # `.copy()` present, `img`'s pixels are independent storage and must
    # not change; without it, `img` is a window onto the same bytes and
    # the overwrite corrupts it too. Verified both ways directly (see the
    # task report): this fails with `.copy()` removed, passes with it.
    rgb[:] = 99
    del rgb
    assert (img.width(), img.height()) == (3, 2)
    assert QColor(img.pixel(1, 0)).red() == 255 and QColor(img.pixel(0, 0)).red() == 0


def test_radargram_image_caches_and_rebuilds_on_display_change():
    ri = RadargramImage(_rg())
    img = ri.image
    assert img is ri.image  # cached
    assert (img.width(), img.height()) == (200, 128)
    ri2 = ri.with_display(percentile=95.0)
    assert ri2.rg is ri.rg and ri2.limit < ri.limit
    ri3 = ri.with_display(colormap_name="grey_white_high")
    # NOTE: the brief's own probe here was
    #   `ri3.image.pixel(0, 0) != img.pixel(0, 0) or ri3.colormap_name != DEFAULT_COLORMAP`
    # -- the right-hand disjunct is `"grey_white_high" != "grey_black_high"`,
    # always true regardless of what the left-hand side (the actual pixel
    # comparison) evaluates to, so the assertion could never fail no matter
    # how `with_display`/`colormap`/`to_rgb8` behaved. Dropped the escape
    # hatch and assert the pixel comparison directly. This is safe, not
    # flaky: `_grey()` builds `grey_black_high[i] = 255 - i` and
    # `grey_white_high[i] = i` for every index `i` in 0..255 exactly (both
    # ramps are whole-integer `linspace` steps), so the two tables disagree
    # at every single index -- there is no amplitude value at which the two
    # colormaps could coincide.
    assert ri3.image.pixel(0, 0) != img.pixel(0, 0)
    assert ri3.colormap_name != DEFAULT_COLORMAP


def test_radargram_image_decimates_very_wide_lines():
    # An exact width, not `<= 4096`: a 1-px-wide image would satisfy `<=`
    # too. `decimate_columns(20_000, 4096)` blocks at `ceil(20_000/4096) = 5`
    # traces per column, giving `ceil(20_000/5) = 4000` columns exactly (no
    # ragged tail: 20_000 / 5 is exact) -- computed independently of
    # `RadargramImage`/`decimate_columns` themselves.
    ri = RadargramImage(Radargram(data=np.zeros((8, 20_000)), dt_ns=0.5, t0_ns=0.0), max_width=4096)
    assert ri.image.width() == 4000


def test_decimation_ragged_tail_scaling_error_is_bounded_at_fit_zoom():
    """m4: a ragged tail (n_traces not an exact multiple of
    decimate_columns' block size) makes paintEvent's `sx = image.width() /
    n_traces` an *average* scale factor rather than the true per-column
    block size, `1 / block`. Not fixed (see the comment in `paintEvent`):
    only reachable on lines wider than `max_width` (8192), and real lines
    are 606-666 traces. Quantifies the resulting error instead of leaving
    it as an unverified claim, so a future change that makes it *worse*
    would be caught, and pins the concrete numbers the review measured.
    """
    n_traces, max_width = 20_001, 2000
    ri = RadargramImage(
        Radargram(data=np.zeros((8, n_traces)), dt_ns=0.5, t0_ns=0.0), max_width=max_width
    )
    block = math.ceil(n_traces / max_width)  # decimate_columns' own block size
    assert (block, ri.image.width()) == (11, 1819)  # the review's own measured numbers
    true_sx = 1.0 / block
    approx_sx = ri.image.width() / n_traces
    # error in image pixels across the *whole* width at fit zoom: sub-pixel.
    assert abs(approx_sx - true_sx) * n_traces == pytest.approx(0.7272727272727927, abs=1e-6)
    assert abs(approx_sx - true_sx) * n_traces < 1.0


def test_radargram_image_with_radargram_keeps_display_settings_swaps_data():
    ri = RadargramImage(_rg(), percentile=90.0, colormap_name="seismic")
    rg2 = _rg(n_traces=64, n_samples=32)
    ri2 = ri.with_radargram(rg2)
    assert ri2.rg is rg2
    assert (ri2.percentile, ri2.colormap_name, ri2.max_width) == (90.0, "seismic", ri.max_width)
    assert (ri2.image.width(), ri2.image.height()) == (64, 32)


def test_the_limit_comes_from_the_reference_when_one_is_given():
    rg = _rg()
    ref = Radargram(data=rg.data * 10, dt_ns=rg.dt_ns, t0_ns=rg.t0_ns)
    ri = RadargramImage(rg, reference=ref)
    assert ri.limit == PercentileClip(99.0).limit(ref.data)
    assert ri.reference is ref


def test_display_and_radargram_changes_keep_or_replace_the_reference():
    rg = _rg()
    ref = Radargram(data=rg.data * 10, dt_ns=rg.dt_ns, t0_ns=rg.t0_ns)
    ri = RadargramImage(rg, reference=ref)
    ri90 = ri.with_display(percentile=90.0)
    assert ri90.reference is ref
    assert ri90.limit == PercentileClip(90.0).limit(ref.data)
    rg2 = _rg(n_traces=64, n_samples=32)
    assert ri.with_radargram(rg2).reference is rg2
    assert ri.with_radargram(rg2, reference=ref).reference is ref


@pytest.fixture
def make_view(qgis_app):
    """Constructs a `ProfileView` and guarantees it is torn down before the
    test process moves on, instead of being left for Python's GC to collect
    whenever it happens to run.

    Every `ProfileView` in this file is parentless (no dock/main-window
    owns it, unlike production use -- see `nsgeo_qgis.plugin`), and every
    test but the ones using this fixture used to just construct one, use
    it, and `return`/fall off the end with no teardown at all. Confirmed
    directly this is a real, not theoretical, hazard: a *shown*, parentless
    `ProfileView` destroyed by GC instead of Qt (reliably reproduced by
    running each of this file's tests individually rather than as a whole
    suite -- collecting them into one process hides it, because the
    QApplication then outlives every widget) segfaults inside
    `libQt5Widgets.so` at interpreter/`QgsApplication` shutdown, not a
    Python-level exception -- widget teardown ordering, not this file's own
    logic.

    m1 correction: neither `deleteLater()` here actually deletes any of
    these widgets -- measured directly with `sip`: `sip.isdeleted(v)` stays
    `False` through `deleteLater()` and even `QApplication.processEvents()`
    afterwards (it only becomes `True` after
    `QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)`,
    which nothing here calls -- every widget built by this fixture leaks
    for the rest of the process, harmlessly). What actually removes the
    segfault hazard is a *different*, immediate side effect of
    `deleteLater()`: it transfers sip's ownership of the widget from Python
    to C++ (`sip.ispyowned(v)`: `True` before the call, `False` after), so
    Python's GC no longer considers itself responsible for destroying a
    C++-owned top-level widget at interpreter shutdown -- there is nothing
    left for it to race Qt's own teardown over. `hide()` removes the same
    hazard independently, by a different route: a top-level window GC
    might still destroy is only dangerous while *shown*, so never leaving
    one shown removes the hazard regardless of who ends up deleting it.
    Both are applied; five-run exit-code sweeps of one previously-crashing
    test confirmed each alone is already sufficient (`hide()` only: 0/0/0/0/0;
    `deleteLater()` only: 0/0/0/0/0), so an explicit
    `sendPostedEvents(None, DeferredDelete)` flush -- which would actually
    delete the widgets -- was measured and is not needed for correctness
    here, only for an object count that nothing in this file checks.
    """
    widgets: list[ProfileView] = []

    def _make() -> ProfileView:
        v = ProfileView()
        widgets.append(v)
        return v

    yield _make
    for v in widgets:
        v.hide()
        v.deleteLater()


def test_decimated_image_paints_the_correctly_scaled_source_rect(make_view):
    """The hazard the task brief calls out by name: `source_rect()` is in
    *unbinned* trace-index units, but a decimated `RadargramImage.image` is
    narrower than `n_traces` pixels. `paintEvent` must scale the rect down
    by `image.width() / n_traces` before using it as a source rect, or a
    zoom into the tail of a wide line samples the wrong (or an
    out-of-bounds, silently-clipped) part of the smaller cached image.

    Real DZT lines (606-666 traces) never exercise this: they are always
    under `max_width`, so a real-file test proves nothing about the scaling
    itself. This builds a line wide enough to decimate, with data chosen so
    each original trace index maps to a distinct, monotonic amplitude, and
    checks that zooming into two different (non-overlapping) trace windows
    reads two distinctly different parts of the cached image, in the
    correct direction, rather than the same (or an undefined) part.
    """
    n_traces, n_samples = 20_000, 8
    data = np.tile(np.arange(n_traces, dtype=float), (n_samples, 1))
    ri = RadargramImage(Radargram(data=data, dt_ns=0.5, t0_ns=0.0), max_width=2000)
    assert (
        ri.image.width() == 2000
    )  # exact: 20_000 / 10 traces per decimated column, no ragged tail

    v = make_view()
    v.resize(VIEW_W, 300)
    v.show()
    v.set_axes(n_traces, n_samples, 0.0, 0.5)
    v.set_image(ri.image)
    assert v.transform is not None
    t = v.transform

    def mean_grey(trace_lo: float, trace_hi: float) -> float:
        v.transform = t.with_window(trace_lo, trace_hi, t.time_lo, t.time_hi)
        shot = v.grab_image()
        r = v.image_rect()
        samples = [
            QColor(shot.pixel(r.left() + x, r.top() + 5)).value()
            for x in range(5, r.width() - 5, 20)
        ]
        return float(np.mean(samples))

    low = mean_grey(0.0, 100.0)  # near-zero amplitude: colormap's neutral grey
    high = mean_grey(19_900.0, 20_000.0)  # near-maximum amplitude: darkest under grey_black_high

    # grey_black_high maps high amplitude to low pixel values (dark); a low
    # trace-index window (small amplitude) must read distinctly lighter
    # than a high trace-index window (large amplitude). If the sx/sy scale
    # factors were dropped (source rect used directly in *decimated* image
    # pixels, or not scaled at all), both windows would read from
    # out-of-range or identical image columns and this would not hold.
    assert low > high + 50  # a wide margin: expected gap is ~127 grey levels


def test_vertical_scaling_reconciles_an_image_shorter_than_n_samples(make_view):
    """m5: `sy = self._image.height() / t.n_samples` is verified only in
    one direction by the horizontal decimation test above -- mutating `sy`
    alone to `1.0` survives the whole suite, because `decimate_columns`
    only ever bins *columns*: on every path built through `RadargramImage`,
    `image.height() == n_samples` always, so `sy` is identically `1.0` on
    every reachable path there. `set_image`/`set_axes` are independent
    public methods, though, and nothing stops a caller from setting an
    image whose height genuinely differs from the axes' sample count.

    Builds a 2-row image directly (bypassing `RadargramImage`, which could
    never produce this mismatch), set against axes declaring 8 samples --
    `sy = 2 / 8 = 0.25` -- and checks that two different time sub-windows
    read the two different image rows in the correct direction. If `sy`
    were `1.0`, both windows would read starting from image row 0..window's
    unscaled `y`, i.e. entirely out of the 2-row image's bounds for the
    lower window, producing indistinguishable (blank/clamped) output
    instead of white-then-black.
    """
    rgb = np.zeros((2, 20, 3), dtype=np.uint8)
    rgb[0, :] = (255, 255, 255)  # image row 0: white -- represents samples [0, 4)
    rgb[1, :] = (0, 0, 0)  # image row 1: black -- represents samples [4, 8)
    img = rgb_to_qimage(rgb)
    assert (img.width(), img.height()) == (20, 2)

    v = make_view()
    v.resize(VIEW_W, 300)
    v.show()
    v.set_axes(20, 8, 0.0, 1.0)  # n_samples=8, dt_ns=1.0 -> time range [0, 8)
    v.set_image(img)
    assert v.transform is not None
    t = v.transform

    def mean_luma(time_lo: float, time_hi: float) -> float:
        v.transform = t.with_window(t.trace_lo, t.trace_hi, time_lo, time_hi)
        shot = v.grab_image()
        r = v.image_rect()
        samples = [
            QColor(shot.pixel(r.left() + x, r.top() + r.height() // 2)).value()
            for x in range(5, r.width() - 5, 20)
        ]
        return float(np.mean(samples))

    top_half = mean_luma(0.0, 4.0)  # samples [0, 4) -> image row 0 (white)
    bottom_half = mean_luma(4.0, 8.0)  # samples [4, 8) -> image row 1 (black)

    assert top_half > 200  # reads the white row
    assert bottom_half < 55  # reads the black row


@pytest.fixture
def view(make_view):
    v = make_view()
    # An 800x300 widget under the original 8-px top margin: a 696x264 image
    # rect, which the hard-coded tick and zoom numbers below are derived from.
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    rg = _rg()
    v.set_axes(
        rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns, distance_along=np.arange(rg.n_traces) / 60.0
    )
    v.set_image(RadargramImage(rg).image)
    return v, rg


def test_paints_the_image_inside_the_margins(view):
    v, rg = view
    shot = v.grab_image()
    r = v.image_rect()
    assert r.left() == MARGIN_LEFT and r.top() == MARGIN_TOP
    inside = [
        QColor(shot.pixel(r.left() + 5 + i, r.top() + 5 + j)).value()
        for i in range(20)
        for j in range(20)
    ]
    assert np.std(inside) > 5  # radargram texture, not a flat fill
    # I6: the old probe was `margin.red() == margin.green() == margin.blue()`,
    # commented "axis gutter is neutral" -- but DEFAULT_COLORMAP is
    # grey_black_high, so *every* radargram pixel already satisfies r==g==b;
    # painting the image straight over both margins (`drawImage(QRectF(r),
    # ...)` -> `drawImage(QRectF(self.rect()), ...)`) still passes this
    # check. Asserting the exact BACKGROUND colour is what actually pins
    # "nothing but background was painted here": real (random) radargram
    # data landing on precisely (250, 250, 250) is not a realistic tie.
    margin = QColor(shot.pixel(5, r.top() + 5))
    assert margin == BACKGROUND


def test_loading_state_when_there_is_no_image(make_view):
    v = make_view()
    v.resize(400, 200)
    v.set_axes(100, 50, 0.0, 0.5)
    v.set_image(None)
    v.grab_image()  # must not raise
    assert v.transform is not None and v.transform.n_traces == 100


@pytest.mark.parametrize(
    ("n_traces", "n_samples"),
    [
        pytest.param(0, 50, id="empty_trace_axis"),
        pytest.param(100, 0, id="empty_sample_axis"),
    ],
)
def test_paint_event_handles_an_empty_axis_without_dividing_by_zero(make_view, n_traces, n_samples):
    """Defect (a) in the task brief: the reference `paintEvent` computed
    `self._image.width() / t.n_traces` (and the symmetric sample-axis
    division) unconditionally, before ever checking whether the axis was
    empty -- a live `ZeroDivisionError` raised from inside a paint event,
    which Qt swallows silently on every repaint (see the module
    docstring), so the widget would just never draw again with no visible
    error. Task 13 makes `n_traces == 0` / `n_samples == 0` a legal,
    constructible `ViewTransform` state deliberately (not something to
    reject), so this must be handled, not converted into "cannot happen".

    An empty axis with a *non-null* `_image` still set is the exact
    combination that reaches the division: `set_image(None)` alone (the
    other loading-state test) never reaches the division line at all,
    since that branch is guarded by `self._image is not None` already.
    """
    v = make_view()
    v.resize(400, 200)
    v.set_axes(n_traces, n_samples, 0.0, 0.5)
    img = QImage(max(1, n_traces), max(1, n_samples), QImage.Format.Format_RGB888)
    img.fill(QColor(0, 0, 0))
    v.set_image(img)
    v.grab_image()  # must not raise ZeroDivisionError
    assert v.transform is not None
    assert (v.transform.n_traces, v.transform.n_samples) == (n_traces, n_samples)


def test_set_axes_rejects_a_mismatched_distance_along_and_logs_it(make_view, message_log):
    """C1a: `distance_along` of the wrong length used to reach
    `_distance_ticks` unvalidated, raising `ValueError: fp and xp are not
    of the same length` from `np.interp` -- inside `paintEvent`, where an
    escaping exception is the segfault hazard C1 is about (see below).
    `set_axes` now rejects the mismatch up front, applies the rest of the
    axes anyway, and logs instead of storing the bad array.
    """
    v = make_view()
    v.resize(VIEW_W, 300)
    v.set_axes(200, 128, -4.0, 0.5, distance_along=np.arange(100) / 60.0)
    v.set_image(RadargramImage(_rg()).image)
    v.grab_image()  # must not raise
    assert v.transform is not None  # the rest of the axes were still applied
    assert v._distance is None  # the mismatched array was rejected, not stored
    assert any("distance_along" in m for m in message_log)


@pytest.mark.parametrize(
    ("t0_ns", "dt_ns"),
    [
        (0.0, 0.0),
        (0.0, -0.5),
        (0.0, -1e-9),
        (0.0, math.nan),
        (0.0, math.inf),
        (math.nan, 0.5),
        (-math.inf, 0.5),
    ],
)
def test_set_axes_rejects_a_non_positive_dt_ns_and_logs_it(make_view, message_log, t0_ns, dt_ns):
    """C1c: `dt_ns == 0` is finite (`ViewTransform.__post_init__` checks
    finiteness only, not positivity) and only explodes later, inside
    `source_rect()` (`(time_lo - t0_ns) / dt_ns`) -- unreachable from real
    data today (`parse_header`/`Radargram.__post_init__` both already
    reject `dt_ns <= 0`), but `set_axes` is a public entry point with no
    caller between it and a header value, so it enforces its own contract.

    The contract is "finite t0_ns and positive finite dt_ns", so every way
    of breaking it is tried, not only `== 0` (#20): a guard written as
    `dt_ns != 0` passed the zero-only version of this test while letting a
    negative `dt_ns` through to flip the time axis.
    """
    v = make_view()
    v.resize(VIEW_W, 300)
    v.set_axes(200, 128, -4.0, 0.5)
    before = v.transform
    assert before is not None  # so "unchanged" below cannot be None is None
    message_log.clear()
    v.set_axes(200, 128, t0_ns, dt_ns)
    assert v.transform is before  # rejected outright; nothing was changed
    v.grab_image()  # must not raise
    assert any("set_axes" in m and "dt_ns" in m for m in message_log), message_log


def test_set_axes_accepts_a_small_positive_dt_ns(make_view, message_log):
    """The other side of the rejection test above: a guard that refused
    everything below some threshold, or every `dt_ns` at all, would pass
    it. A tiny but positive, finite step is a valid axis."""
    v = make_view()
    v.resize(VIEW_W, 300)
    v.set_axes(200, 128, -4.0, 1e-6)
    assert v.transform is not None
    assert v.transform.dt_ns == 1e-6
    assert not [m for m in message_log if "set_axes" in m]


def test_paint_event_survives_an_empty_trace_axis_with_a_matching_empty_distance_array(make_view):
    """C1b: the empty-trace-axis state defect (a) was fixed to make safe --
    `n_traces == 0` is Task 13's own legal, deliberate empty-axis state.
    A *correctly* length-matched (both zero) `distance_along` passes
    `set_axes`'s C1a length check (0 == 0) and used to still reach
    `np.interp` with an empty `xp`, raising `ValueError: array of sample
    points is empty` from inside `_distance_ticks`, called from
    `paintEvent` -- the task's own named defect (a) was only half closed.

    Calls `_distance_ticks` directly, not only through `grab_image()`:
    `paintEvent`'s own outer `except Exception` (C1's generic mechanism)
    would otherwise also catch a `ValueError` escaping this specific guard,
    making `grab_image()` alone unable to tell "this guard exists" apart
    from "some *other* guard caught it instead" -- confirmed directly by
    mutating this guard away: `grab_image()` alone still did not raise
    (paintEvent's own catch-all covered for it), but calling
    `_distance_ticks` directly did raise, which is the assertion below.
    """
    v = make_view()
    v.resize(400, 200)
    v.set_axes(0, 50, 0.0, 0.5, distance_along=np.array([]))
    assert v.transform is not None
    assert v.transform.n_traces == 0
    assert v._distance_ticks(v.transform) == []  # must not raise ValueError
    v.grab_image()  # must not raise either, end to end


def test_paint_event_survives_an_unexpected_exception_across_two_repaints(
    view, monkeypatch, message_log
):
    """C1, the generic mechanism: `paintEvent` must survive *any* exception
    raised while painting, not only the three specific inputs (C1a/b/c)
    rejected earlier at their own source, and specifically survive a
    *second* repaint after the first -- an exception that truly escapes
    `paintEvent` uncaught (through PyQt's C++/Python virtual-method
    boundary) only warns on the first repaint and segfaults the process on
    the next one (confirmed directly, including the exact diagnostic Qt
    prints first: "QPaintDevice: Cannot destroy paint device that is being
    painted"). Forces the failure via monkeypatching rather than hunting
    for another real input, the same reasoning as
    `test_mouse_move_survives_a_broken_pan_transform_instead_of_leaking_to_qt`.

    What this test can and cannot distinguish, measured directly rather
    than assumed (see the task report for the full investigation): removing
    *both* `except Exception` and `finally: painter.end()` together (the
    full pre-C1 shape) reproduces the segfault reliably, on the second
    `grab_image()` call below. Removing only one of the two does not --
    each independently keeps `painter.end()` called before any exception
    can reach that C++ boundary (`finally` runs regardless of which
    exception type escaped the `except`; a locally-scoped `painter` with no
    other reference is destructed, calling `end()` implicitly, the moment
    `paintEvent` returns even with no `finally` at all if `except` already
    caught the exception). So this test cannot tell "both present" apart
    from "either one present"; it can only tell "both present" apart from
    "neither present", which is exactly the shape defect (a) originally
    shipped in and C1 fixed.

    N3: the guard correctly stops the segfault either way, but if the
    `_log(...)` call inside the `except` is ever dropped, the failure
    becomes completely invisible -- no crash, no traceback, no log line,
    just a widget that silently stops painting. Asserting only "the
    process survives" (as this test originally did) does not catch that;
    added an assertion that something was actually logged.
    """
    v, rg = view

    def boom(self, p, r, t):
        raise RuntimeError("simulated paint failure")

    monkeypatch.setattr(ProfileView, "_paint_axes", boom)
    v.grab_image()  # first repaint: must not raise
    v.grab_image()  # second repaint: an exception that escaped uncaught would crash here
    assert any("could not paint the profile view" in m for m in message_log)


def test_cursor_is_drawn_at_the_trace(view):
    v, rg = view
    v.set_cursor(100)
    shot = v.grab_image()
    r = v.image_rect()
    # m3: a single exact pixel column with zero tolerance (mutation
    # sensitivity was fine -- the `+ 0.5` removal is killed -- but a pen
    # width or device-pixel-ratio change would break this for no
    # behavioural reason). A +-1px window is just as sensitive to the real
    # mutation and not brittle to a 1px rendering shift.
    x = int(round(r.left() + v.transform.x_of_trace(100.5)))
    found = any(
        QColor(shot.pixel(x + dx, r.top() + y)).red() > 200
        and QColor(shot.pixel(x + dx, r.top() + y)).blue() < 120
        for dx in (-1, 0, 1)
        for y in range(10, r.height() - 10, 7)
    )
    assert found, CURSOR_COLOUR.name()


def test_mouse_move_emits_the_trace_under_the_cursor(view):
    v, rg = view
    got = []
    v.trace_hovered.connect(got.append)
    r = v.image_rect()
    # m2: the old probe was `r.width() // 2` = 348, and `348 / 696` is
    # *exactly* 0.5 in IEEE 754 -- `trace_of_x(348) == 100.0` exactly, one
    # ULP from flipping `trace_index_at` to 99 (confirmed:
    # `trace_index_at(nextafter(348, 0)) == 99`), and coupled to this
    # fixture's specific 800px width for no reason connected to what the
    # test names. `r.width() // 3` = 232 is `1/3` of 696 exactly but lands
    # on 66.666..., nowhere near an integer boundary.
    # send_hover, not QTest.mouseMove: Qt 6's QTest mouse state leaks across
    # files and can swallow the move (M9 spec 3.2c).
    send_hover(v, QPoint(r.left() + r.width() // 3, r.top() + 20))
    assert got and got[-1] == v.transform.trace_index_at(r.width() // 3) == 66


def test_hover_outside_the_image_rect_emits_nothing(view):
    """N1: `if 0 <= x < self.transform.width: self.trace_hovered.emit(...)`
    had no test at all -- mutating it to `if True:` (the reviewer's own
    mutation) passed 44/44. Decided behaviour: a pointer in the axis
    margins is not "over" any trace, so hovering there must emit nothing --
    matches the reviewer's own reproduction directly (widget x=5, in the
    left axis gutter, local x=-51, emits nothing today; with the guard
    removed it would emit `trace_hovered(0)`).
    """
    v, rg = view
    got = []
    v.trace_hovered.connect(got.append)
    r = v.image_rect()
    assert r.left() > 5  # sanity: widget x=5 really is left of image_rect for this fixture
    # send_hover, not QTest.mouseMove: on Qt 6 a swallowed move would leave
    # `got == []` true without the guard ever running (M9 spec 3.2c).
    send_hover(v, QPoint(5, r.top() + 20))  # left margin: local x = 5 - r.left() < 0
    assert got == []


def test_wheel_zooms_about_the_cursor_and_emits_view_changed(view):
    v, rg = view
    changed = []
    v.view_changed.connect(lambda: changed.append(1))
    r = v.image_rect()
    before = v.transform
    anchor_x, anchor_y = r.width() // 2, r.height() // 2
    # m10: the span-halving assertion below is satisfied by `zoomed(factor,
    # 0.0, 0.0)` too (an anchor-ignoring mutation survived) -- it only
    # checks that *some* zoom happened, never that it happened *about the
    # cursor*. The defining property of an anchor-preserving zoom is that
    # the trace under the anchor pixel is the same trace before and after;
    # a zoom that ignores the anchor and always zooms toward the origin
    # moves that trace instead.
    anchor_trace_before = before.trace_of_x(anchor_x)
    v.zoom_at(2.0, anchor_x, anchor_y)
    assert changed and v.transform.trace_hi - v.transform.trace_lo == pytest.approx(100.0)
    assert v.transform.trace_of_x(anchor_x) == pytest.approx(anchor_trace_before)
    v.fit()
    assert (v.transform.trace_lo, v.transform.trace_hi) == (before.trace_lo, before.trace_hi)


def test_wheel_event_zooms_about_the_cursor(view):
    """I1: `wheelEvent` had no positive test at all -- mutating
    `if steps: self.zoom_at(...)` to `if False: ...` passed the whole
    suite. The only test that dispatches a real `QWheelEvent`
    (the degenerate-factor guard test) asserts `not excepthook_calls` and
    `v.transform == before`, both of which are exactly what a do-nothing
    `wheelEvent` also produces -- it cannot distinguish "the guard caught a
    bad input" from "the feature does nothing". This dispatches an
    ordinary, single-notch wheel tick (`angleDelta = (0, 120)`, the
    standard delta) at a known anchor and asserts the resulting window
    against hard-coded numbers, independently derived from
    `ViewTransform.zoomed`'s own documented formula (not by calling
    `zoom_at`/`wheelEvent` themselves to produce the expected value).
    """
    v, rg = view
    r = v.image_rect()
    assert (r.left(), r.top()) == (56, 22)  # the numbers below assume this fixture's exact geometry
    ev = QWheelEvent(
        QPointF(404, 154),
        QPointF(404, 154),
        QPoint(0, 0),
        QPoint(0, 120),  # one standard wheel notch
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(v, ev)
    t = v.transform
    # steps = 120/120.0 = 1.0; factor = 1.25**1.0 = 1.25; anchor (348, 132)
    # local, i.e. widget point (404, 154) with this fixture's margins.
    assert (t.trace_lo, t.trace_hi) == (pytest.approx(20.0), pytest.approx(180.0))
    assert (t.time_lo, t.time_hi) == (pytest.approx(2.4), pytest.approx(53.6))


_CTRL = Qt.KeyboardModifier.ControlModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier
_ZOOMED_TRACES = (20.0, 180.0)  # one notch in at (404, 154): see the test above
_ZOOMED_TIMES = (2.4, 53.6)


@pytest.mark.parametrize(
    ("mods", "angle", "traces_zoomed", "times_zoomed"),
    [
        pytest.param(_CTRL, (0, 120), True, False, id="ctrl-along-the-line-only"),
        pytest.param(_SHIFT, (0, 120), False, True, id="shift-time-only"),
        # macOS, and some Linux mice, send Shift+wheel as a sideways scroll.
        pytest.param(_SHIFT, (120, 0), False, True, id="shift-sent-sideways-time-only"),
        pytest.param(_CTRL | _SHIFT, (0, 120), True, True, id="ctrl-shift-both"),
        # Without Shift a sideways scroll (a trackpad swipe) still zooms nothing.
        pytest.param(Qt.KeyboardModifier.NoModifier, (120, 0), False, False, id="sideways-nothing"),
        pytest.param(_CTRL, (120, 0), False, False, id="ctrl-sideways-nothing"),
    ],
)
def test_wheel_with_ctrl_or_shift_zooms_one_axis(view, mods, angle, traces_zoomed, times_zoomed):
    v, _rg = view
    before = v.transform
    ev = QWheelEvent(
        QPointF(404, 154),
        QPointF(404, 154),
        QPoint(0, 0),
        QPoint(*angle),
        Qt.MouseButton.NoButton,
        mods,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(v, ev)
    t = v.transform
    traces = _ZOOMED_TRACES if traces_zoomed else (before.trace_lo, before.trace_hi)
    times = _ZOOMED_TIMES if times_zoomed else (before.time_lo, before.time_hi)
    assert (t.trace_lo, t.trace_hi) == pytest.approx(traces)
    assert (t.time_lo, t.time_hi) == pytest.approx(times)


def test_middle_drag_pans_the_view(view):
    """I2: middle-button pan had no positive test either -- deleting
    `self.transform = self.transform.panned(d.x(), d.y())` from
    `_handle_mouse_move` passed the whole suite, for the same reason as I1:
    the only test dispatching a middle-button drag
    (`test_mouse_move_survives_a_broken_pan_transform_instead_of_leaking_to_qt`)
    monkeypatches `panned` to raise and asserts nothing changed, which also
    holds if `panned` is never called at all.

    First zooms in (fit zoom clamps a pan to nothing, since the window
    already spans the full data extent -- `with_window`'s
    `n_traces - t_span` clamp is `0` there), then drags the middle button
    by a known pixel delta and asserts the resulting window against
    hard-coded numbers, independently derived from `ViewTransform.panned`'s
    own documented formula.
    """
    v, rg = view
    r = v.image_rect()
    v.zoom_at(2.0, r.width() // 2, r.height() // 2)
    assert (v.transform.trace_lo, v.transform.trace_hi) == (
        pytest.approx(50.0),
        pytest.approx(150.0),
    )
    assert (v.transform.time_lo, v.transform.time_hi) == (pytest.approx(12.0), pytest.approx(44.0))
    QTest.mousePress(
        v,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 200, r.top() + 100),
    )
    _send_move_while_pressed(
        v, QPoint(r.left() + 250, r.top() + 120), held_button=Qt.MouseButton.MiddleButton
    )
    t = v.transform
    # panned(dx=+50, dy=+20) on a (trace_lo=50, trace_hi=150, time_lo=12,
    # time_hi=44) window: dt = -50/696*100, ds = -20/264*32.
    assert t.trace_lo == pytest.approx(42.81609195402299)
    assert t.trace_hi == pytest.approx(142.816091954023)
    assert t.time_lo == pytest.approx(9.575757575757576)
    assert t.time_hi == pytest.approx(41.57575757575758)


def test_stuck_pan_is_not_armed_by_a_later_non_middle_release(view):
    """I3: `_pan_last` was only ever cleared by a *middle-button*
    `mouseReleaseEvent`, and `_handle_mouse_move` checked `_pan_last is not
    None` before consulting any button state at all. A middle-press
    (arming panning) followed by an unrelated left click left `_pan_last`
    set after the left release, so the *next* mouse move -- with no
    button held at all -- was read as an in-progress pan and moved the
    view. Measured by the reviewer: middle-press, left-press, left-release,
    one button-less move -- panned 14.4 traces on a view zoomed to a
    100-trace window.

    Fixed by checking `event.buttons() & MiddleButton` in the move handler
    itself (authoritative regardless of which release path got there,
    including one this widget cannot see coming, like losing focus
    mid-drag), rather than trying to clear `_pan_last` from every place
    that might need to.

    N5: this test used to also assert `v._pan_last is not None` right
    after the left release, pinning the *absence* of any defensive
    clearing at that specific point -- but two strictly *safer*
    implementations (clearing `_pan_last` on a left release too; clearing
    it on any release) both fail that mid-sequence assertion despite
    fixing the same bug correctly. A test that rejects a better
    implementation of the thing it's testing is a liability, not a
    guard-rail. Loosened to assert only the property that actually
    matters -- the view does not get stuck panning -- not the exact
    intermediate value of a private attribute along the way.
    """
    v, rg = view
    r = v.image_rect()
    v.zoom_at(2.0, r.width() // 2, r.height() // 2)  # give panning room to move
    before = v.transform
    QTest.mousePress(
        v,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 200, r.top() + 100),
    )
    assert v._pan_last is not None
    QTest.mousePress(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 200, r.top() + 100),
    )
    QTest.mouseRelease(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 200, r.top() + 100),
    )
    # A plain, button-less move must not pan the view. `QTest.mouseMove`
    # cannot be used for this step: the middle button was never released
    # (that omission is the point -- see the docstring), so Qt's own
    # tracked button state still shows it held, and a plain
    # `QTest.mouseMove` would silently not be delivered at all for the
    # same reason `_send_move_while_pressed` exists (a `QTest.mouseMove`
    # while any button is logically down is not reliably delivered in this
    # environment) -- which would make this assertion pass for the wrong
    # reason (the handler never ran) rather than because the guard
    # actually held. Sending the event directly with `buttons=NoButton`
    # bypasses that and is also the more faithful simulation of what this
    # finding is really about: a move that arrives with no button
    # information Qt's own release bookkeeping ever confirmed.
    _send_move_while_pressed(
        v, QPoint(r.left() + 400, r.top() + 100), held_button=Qt.MouseButton.NoButton
    )
    assert v.transform == before  # the property that matters: no stuck pan
    assert v._pan_last is None  # not armed afterwards either, however that came about


def test_wheel_event_survives_a_degenerate_zoom_factor_instead_of_leaking_to_qt(view, monkeypatch):
    """Defect (b) in the task brief: `ViewTransform` raises on non-finite
    input, and `wheelEvent` feeds it a computed factor (`1.25 ** steps`)
    straight from raw event data with no validation. `wheelEvent` is a
    Qt-invoked virtual method override, not an ordinary Python call: an
    exception escaping it is reported to `sys.excepthook` and otherwise
    vanishes -- confirmed directly (see the task report) that PyQt5 does
    exactly this rather than propagate or abort, so "no exception reached
    the test" is not by itself proof of anything. Installing a capturing
    `sys.excepthook` before dispatching a real `QWheelEvent` and asserting
    it was *not* called is what actually distinguishes "the guard caught
    it" from "the guard doesn't exist and Qt quietly ate it".

    An `angleDelta().y()` of -100_000_000 makes `steps` around -833_333;
    `1.25 ** steps` underflows to exactly `0.0` in IEEE 754 double
    arithmetic (confirmed directly), which then raises `ZeroDivisionError`
    inside `ViewTransform.zoomed` -- not the `ValueError` the brief's
    framing of this defect might suggest, which is exactly why the guard
    in `wheelEvent` must catch `Exception` broadly.
    """
    v, rg = view
    before = v.transform
    excepthook_calls: list[tuple] = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: excepthook_calls.append(a))

    ev = QWheelEvent(
        QPointF(10, 10),
        QPointF(10, 10),
        QPoint(0, 0),
        QPoint(0, -100_000_000),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(v, ev)

    assert not excepthook_calls, f"exception leaked out of wheelEvent: {excepthook_calls}"
    assert v.transform == before  # degenerate zoom rejected, last good transform kept

    # the widget must still be responsive afterwards, not stuck:
    v.zoom_at(2.0, 100, 100)
    assert v.transform.trace_hi - v.transform.trace_lo == pytest.approx(100.0)


def test_mouse_move_survives_a_broken_pan_transform_instead_of_leaking_to_qt(view, monkeypatch):
    """The `mouseMoveEvent` half of defect (b). There is no realistic mouse
    delta that makes `ViewTransform.panned` raise (widths/heights are
    always >= 1, and `d.x()`/`d.y()` are ordinary finite pixel deltas), so
    this forces the failure `panned()` is guarded against directly, by
    monkeypatching it to raise -- exercising the guard itself rather than
    hunting for a real-world input that happens to trigger it, which the
    brief's own defect note does not claim exists either ("a bad factor or
    delta *would* produce one", not "does under normal use").
    """
    v, rg = view
    before = v.transform
    excepthook_calls: list[tuple] = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: excepthook_calls.append(a))

    def boom(self, dx, dy):
        raise ValueError("simulated non-finite pan")

    monkeypatch.setattr(ViewTransform, "panned", boom)

    r = v.image_rect()
    QTest.mousePress(
        v,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, r.top() + 50),
    )
    assert v._pan_last is not None  # sanity: the press really armed panning
    _send_move_while_pressed(
        v, QPoint(r.left() + 150, r.top() + 60), held_button=Qt.MouseButton.MiddleButton
    )

    assert not excepthook_calls, f"exception leaked out of mouseMoveEvent: {excepthook_calls}"
    assert v.transform == before  # panned() never returned; last good transform kept


def test_mouse_press_and_release_report_a_failure_instead_of_leaking_to_qt(
    view, monkeypatch, message_log
):
    """Both are Qt-invoked overrides with real logic in them now (the
    cutoff grab, the lost-release abandon, the selection commit), so each
    guards its own body the way `mouseMoveEvent` does. Forced here by
    making a helper each one calls raise, as the pan test above does."""
    v, _ = view
    excepthook_calls: list[tuple] = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: excepthook_calls.append(a))
    r, t, ly = _on_line(v)

    def boom(*_):
        raise RuntimeError("simulated")

    monkeypatch.setattr(v, "_near_cutoff", boom)
    _press_left(v, r.left() + 100, r.top() + ly)
    assert not excepthook_calls, f"exception leaked out of mousePressEvent: {excepthook_calls}"
    assert [m for m in message_log if "mouse press" in m and "simulated" in m]

    monkeypatch.undo()
    monkeypatch.setattr(sys, "excepthook", lambda *a: excepthook_calls.append(a))
    monkeypatch.setattr(v, "clear_selection", boom)
    _press_left(v, r.left() + 100, r.top() + 50)  # a plain click: its release clears
    _release_left(v, r.left() + 100, r.top() + 50)
    assert not excepthook_calls, f"exception leaked out of mouseReleaseEvent: {excepthook_calls}"
    assert [m for m in message_log if "mouse release" in m and "simulated" in m]


def test_shift_click_and_pick_mode_request_picks(view):
    v, rg = view
    picks = []
    v.pick_requested.connect(lambda t, time_ns: picks.append((t, time_ns)))
    r = v.image_rect()
    p = QPoint(r.left() + 40, r.top() + 30)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, p)
    assert len(picks) == 1 and picks[0][0] == v.transform.trace_index_at(40)
    assert picks[0][1] == pytest.approx(v.transform.time_of_y(30))
    v.set_pick_mode(True)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert len(picks) == 2


def test_drag_selects_a_trace_range(view):
    """NOTE on `_send_move_while_pressed`: the brief's own reference test
    used plain `QTest.mouseMove` for the drag step. Confirmed directly
    (see the task report) that in this environment (offscreen QPA), a
    `QTest.mouseMove` sent while a button is still logically down (i.e.
    between `QTest.mousePress` and the matching `mouseRelease`) is never
    delivered to `mouseMoveEvent` at all -- as given, this test's drag
    step is a silent no-op and `sel` would stay empty regardless of
    whether drag-selection actually works. Swapped in a directly
    constructed and sent `QMouseEvent` for that one step only; the press
    and release endpoints (which do not depend on a mid-drag move) are
    unchanged.
    """
    v, rg = view
    sel = []
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    r = v.image_rect()
    QTest.mousePress(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, r.top() + 50),
    )
    _send_move_while_pressed(v, QPoint(r.left() + 300, r.top() + 50))
    QTest.mouseRelease(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 300, r.top() + 50),
    )
    assert sel == [(28, 86)]  # floor(100/696*200), floor(300/696*200)


def test_drag_right_to_left_still_emits_a_normalised_range(view):
    """I9 (live behaviour gap, not just coverage): dragging backwards --
    from a higher trace to a lower one -- was untested end to end. Without
    `set_selection`'s `min(a, b), max(a, b)` normalisation, dragging from
    trace 86 back to trace 28 would store `(86, 28)` as-is: `_paint_selection`
    would `fillRect` a negative width (drawing nothing) and
    `range_selected` would hand a downstream consumer a reversed range.
    Same trace range as `test_drag_selects_a_trace_range`, dragged in the
    opposite direction, and it must emit the identical, normalised result.
    """
    v, rg = view
    sel = []
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    r = v.image_rect()
    QTest.mousePress(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 300, r.top() + 50),
    )
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() + 50))
    QTest.mouseRelease(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, r.top() + 50),
    )
    assert sel == [(28, 86)]  # normalised the same as the forward drag, not (86, 28)


def test_set_selection_normalises_reversed_bounds(view):
    v, rg = view
    v.set_selection(86, 28)
    assert v._selection == (28, 86)


def test_selection_bounds_use_the_trace_after_b_for_the_right_edge(view):
    """I9: `_paint_selection`'s right edge is `x_of_trace(b + 1)`, not
    `x_of_trace(b)` -- the selection is inclusive of trace `b`, so its
    right edge is the *start* of the next trace. `_selection_bounds`
    makes this a plain value a test can assert on directly, instead of
    only being provable by locating a 1-trace-wide sliver of a dashed
    line in a rendered image.
    """
    v, rg = view
    v.set_selection(20, 40)
    x0, x1 = v._selection_bounds(v.transform)
    assert x0 == pytest.approx(v.transform.x_of_trace(20))
    assert x1 == pytest.approx(v.transform.x_of_trace(41))  # b + 1, not b
    assert x1 != pytest.approx(v.transform.x_of_trace(40))  # what the mutation would give


def test_selection_is_actually_rendered(view):
    """Consumption check alongside the bounds unit test above: proves
    `_paint_selection` draws the band `_selection_bounds` describes, and
    only that band (#20).

    A bare "some pixel changed" probe would also pass a band painted over
    the whole image, one starting at the image's left edge, one drawn
    without its fill, or one without its dashed edges; each assertion
    below rules out one of those. The
    edges are found within +/-1 px of `_selection_bounds`, since how Qt
    rasterises a fractional x is not something this test pins.
    """
    v, rg = view
    v.clear_selection()
    cleared = v.grab_image()
    v.set_selection(20, 40)
    selected = v.grab_image()
    r = v.image_rect()
    x0, x1 = v._selection_bounds(v.transform)
    left, right = r.left() + x0, r.left() + x1
    rows = range(r.top() + 10, r.bottom() - 10, 23)

    def unchanged(x: int) -> bool:
        return all(cleared.pixel(x, y) == selected.pixel(x, y) for y in rows)

    # The fill: well inside the band, every sampled row is tinted.
    middle = int((left + right) / 2)
    assert all(cleared.pixel(middle, y) != selected.pixel(middle, y) for y in rows)

    # Both dashed edges, each within a pixel of where the bounds put it.
    # Told apart from the fill by colour: the opaque SELECTION_EDGE is far
    # bluer than red (198 vs 48), which the alpha-60 fill over the grey
    # radargram never gets near (at most ~35), so the fill's own pixels
    # inside the window cannot satisfy this.
    def edge_coloured(x: int) -> bool:
        colours = (QColor(selected.pixel(x, y)) for y in range(r.top(), r.bottom()))
        return any(c.blue() - c.red() > 100 for c in colours)

    assert any(edge_coloured(int(left) + dx) for dx in (-1, 0, 1))
    assert any(edge_coloured(int(right) + dx) for dx in (-1, 0, 1))
    # Nothing outside the band: not from the image's left edge, not past
    # its right edge.
    assert unchanged(r.left() + 2)
    assert unchanged(int(left) - 4)
    assert unchanged(int(right) + 4)
    assert unchanged(r.right() - 2)


def test_pick_positions_use_the_trace_centre_and_the_time(view):
    """I9: `_pick_positions`' computation, in isolation. Mirrors
    `_selection_bounds`'s reasoning above."""
    v, rg = view
    v.set_picks([(100, 10.0)])
    [(x, y)] = v._pick_positions(v.transform)
    assert x == pytest.approx(v.transform.x_of_trace(100.5))
    assert y == pytest.approx(v.transform.y_of_time(10.0))


def test_set_picks_renders_a_marker_at_the_correct_position(view):
    """I9: `set_picks()` was never called by any test in the suite, so
    `_paint_picks` never ran with a non-empty list -- both `x = r.left()`
    and `y = r.top()` pinning mutations (every pick drawn in the top-left
    corner) survived. Renders one pick and searches a small neighbourhood
    of its *expected*, independently-computed position for `PICK_COLOUR`,
    and separately confirms nothing pick-coloured sits in the corner a
    pinning mutation would draw at instead.
    """
    v, rg = view
    v.set_picks([(100, 10.0)])
    shot = v.grab_image()
    r = v.image_rect()
    x = int(round(r.left() + v.transform.x_of_trace(100.5)))
    y = int(round(r.top() + v.transform.y_of_time(10.0)))

    def is_pick_coloured(px: int, py: int) -> bool:
        c = QColor(shot.pixel(px, py))
        return c.red() > 180 and c.green() < 120 and c.blue() < 80

    found = any(is_pick_coloured(x + dx, y - 4 + dy) for dx in range(-4, 5) for dy in range(-4, 5))
    assert found, PICK_COLOUR.name()
    corner = any(
        is_pick_coloured(r.left() + dx, r.top() + dy) for dx in range(5) for dy in range(5)
    )
    assert not corner  # a "pinned to r.left()/r.top()" mutation would draw here instead


def test_right_button_release_does_not_end_or_commit_a_left_drag(view):
    """I4: `mouseReleaseEvent`'s generic branch used to run for *any*
    released button, not just the left one `mousePressEvent` arms
    `_press`/`_dragging` for. Measured by the reviewer: left-press at
    x=100, drag to x=300, then press-and-release the *right* button --
    `range_selected` fired `(28, 86)` from a button that never started the
    selection. A right-button click landing mid-drag must leave the drag
    alone: no emission, and the drag must still be completable afterwards
    by the left button that actually started it.
    """
    v, rg = view
    sel = []
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    r = v.image_rect()
    QTest.mousePress(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, r.top() + 50),
    )
    _send_move_while_pressed(v, QPoint(r.left() + 300, r.top() + 50))
    assert v._dragging  # the drag is genuinely in progress before the right click lands
    QTest.mousePress(
        v,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 300, r.top() + 50),
    )
    QTest.mouseRelease(
        v,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 300, r.top() + 50),
    )
    assert sel == []  # not committed by the right button
    assert v._press is not None  # the left-button drag is still in progress
    QTest.mouseRelease(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 300, r.top() + 50),
    )
    assert sel == [(28, 86)]  # the left button that actually started it still commits it


# ---- clearing the selection (walkthrough Tweak 3) --------------------------


def test_a_plain_click_clears_an_existing_selection(view):
    """The author's walkthrough: 'I can't get the band to disappear ... I
    haven't figured out how to clear the profile selection. I assumed it'd
    be right click but no luck.' A plain left-click -- press and release
    with no drag in between -- is the conventional gesture in a viewer
    like this one, and `mousePressEvent`/`mouseReleaseEvent` are already
    positioned to tell it apart from a drag via `_dragging`.
    """
    v, rg = view
    cleared = []
    v.selection_cleared.connect(lambda: cleared.append(True))
    v.set_selection(20, 40)
    assert v._selection == (20, 40)  # sanity: really set
    r = v.image_rect()
    p = QPoint(r.left() + 100, r.top() + 50)

    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)

    assert v._selection == (-1, -1)
    assert len(cleared) == 1


def test_a_drag_still_commits_a_range_and_does_not_clear(view):
    """The click-to-clear gesture must not swallow the drag-to-select one:
    a real drag still commits a range exactly as before, and does not also
    fire `selection_cleared`."""
    v, rg = view
    sel = []
    cleared = []
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    v.selection_cleared.connect(lambda: cleared.append(True))
    r = v.image_rect()
    QTest.mousePress(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, r.top() + 50),
    )
    _send_move_while_pressed(v, QPoint(r.left() + 300, r.top() + 50))
    QTest.mouseRelease(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 300, r.top() + 50),
    )

    assert sel == [(28, 86)]
    assert cleared == []


def test_a_pick_click_does_not_clear_the_selection(view):
    """`mousePressEvent` returns early when `_pick_mode` or Shift is held,
    so a pick never arms `_press` -- the click-to-clear branch in
    `mouseReleaseEvent` is gated on `_press is not None` and so never runs
    for a pick either."""
    v, rg = view
    cleared = []
    v.selection_cleared.connect(lambda: cleared.append(True))
    v.set_selection(20, 40)
    r = v.image_rect()
    p = QPoint(r.left() + 100, r.top() + 50)

    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, p)

    assert v._selection == (20, 40)
    assert cleared == []


def test_a_shift_held_release_does_not_clear_a_plain_press(view):
    """Finding 4 (M7 walkthrough re-review): a plain press (no modifier)
    followed by a release with Shift held -- no drag in between -- used
    to clear the selection anyway, because `mouseReleaseEvent` never
    checked the modifier at all; only `mousePressEvent` did. Shift is
    pick territory (see `mousePressEvent`'s own `_pick_mode or shift`
    guard) -- the release path must treat it the same way, or releasing
    Shift a moment too late after an ordinary click turns an accidental
    modifier into data loss.
    """
    v, rg = view
    cleared = []
    v.selection_cleared.connect(lambda: cleared.append(True))
    v.set_selection(20, 40)
    r = v.image_rect()
    p = QPoint(r.left() + 100, r.top() + 50)

    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, p)

    assert v._selection == (20, 40)
    assert cleared == []


def test_depth_axis_uses_the_velocity_model(view):
    """I7: the brief's own probe here, corrected for the and/or precedence
    bug (see the note kept below), still only checked `labels[0] == "0"` --
    which the reviewer showed both the real and a velocity-bypassed
    (`depths = times` directly) computation satisfy, since both axes
    happen to include a "0" tick with this fixture's numbers. That leaves
    the whole test proving only that setting a velocity produces *some*
    labels, not that the model was actually used.

    `rg` here (`_rg()`) is t0_ns=-4.0, n_samples=128, dt_ns=0.5, so time
    runs [-4.0, 60.0]. With `VelocityModel.constant(0.1)`,
    depth = 0.05 * time_ns, giving depths [-0.2, 3.0] ->
    nice_ticks step 1.0 -> ticks 0,1,2,3. With the model bypassed (depths
    == times directly), nice_ticks(-4, 60) steps at 20 -> ticks 0,20,40,60
    -- a completely different list, not just a different `labels[0]`.
    Asserting the exact label list is independent of `nice_ticks` itself
    (an already-tested pure function; the property under test is that
    `_depth_ticks` feeds it *depths*, not raw times) and distinguishes the
    two cases completely, not just at one index.
    """
    v, rg = view
    v.set_velocity(VelocityModel.constant(0.1))
    labels = v.depth_tick_labels()
    # NOTE: the brief's own probe here was
    #   `labels and labels[0].startswith("-") or labels[0] == "0"`
    # `and`/`or` precedence makes this `(labels and labels[0].startswith("-"))
    # or (labels[0] == "0")` -- if `labels` were ever empty, the left disjunct
    # is `[]` (falsy) and evaluation falls through to `labels[0] == "0"`,
    # indexing an empty list: `IndexError`, not a clean assertion failure.
    # Depth is drawn only from time 0 on the shown clock (#11), so the span is
    # depths [0, 3] and nice_ticks steps by 0.5.
    assert labels == ["0", "0.5", "1", "1.5", "2", "2.5", "3"]

    # tick *positions* are untested by the label list alone (`out.append((...,
    # 0.0))` also survives a labels-only check): each depth tick's y must be
    # the transform's own y_of_time at that depth's interpolated time, not a
    # pinned constant. Values below computed independently (np.linspace/
    # depth_at/y_of_time), not by calling `_depth_ticks` itself.
    ys = [y for _, y in v._depth_ticks(v.transform)]
    assert ys == [
        pytest.approx(expected) for expected in (16.5, 57.75, 99.0, 140.25, 181.5, 222.75, 264.0)
    ]


def test_time_ticks_use_the_actual_time_range_and_positions(view):
    """I8: `_time_ticks` (factored out of `_paint_axes`, mirroring
    `_depth_ticks`/`_distance_ticks`) had no dedicated return value to
    assert on before this refactor -- two of the review's seven `_paint_axes`
    survivors are specifically `nice_ticks(t.time_lo, t.time_hi) ->
    nice_ticks(0.0, 1.0)` and `y = r.top() + y_of_time(tick) -> y = r.top()`.
    Hard-coded values, independently derived (see the task report): this
    fixture's time range at fit zoom happens to share numbers with the
    depth-tick test above (a fixture coincidence, not a reason to skip
    asserting them here -- this method has its own mutations neither of the
    other two tick methods exercise).
    """
    v, rg = view
    ticks = v._time_ticks(v.transform)
    assert [label for label, _ in ticks] == ["0", "20", "40", "60"]
    ys = [y for _, y in ticks]
    assert ys == [pytest.approx(expected) for expected in (16.5, 99.0, 181.5, 264.0)]


def test_time_ticks_are_actually_rendered_in_the_left_margin(view):
    """Consumption check alongside the value test above: `for tick in
    self._time_ticks(t): ...` -> `for tick in []` would leave
    `_time_ticks` itself correct but never drawn."""
    v, rg = view
    shot = v.grab_image()
    r = v.image_rect()
    tick_y = int(round(r.top() + 99.0))  # the "20" tick
    between_ticks_y = tick_y + 20  # no tick mark expected here
    assert QColor(shot.pixel(r.left() - 2, tick_y)).red() < 150
    assert QColor(shot.pixel(r.left() - 2, between_ticks_y)).red() > 200


def _has_ink(shot, x0, x1, y0, y1):
    return any(QColor(shot.pixel(x, y)).red() < 150 for x in range(x0, x1) for y in range(y0, y1))


def test_caption_row_sits_above_the_topmost_tick_label():
    """Issue #7: the "ns"/"m" captions have their own row, and a tick label
    (a 16-px rect centred on its tick) at the very top of the axis starts
    below it -- so no top tick, not even `time_zero`'s "0", collides."""
    assert CAPTION_ROW <= MARGIN_TOP - 8


@pytest.mark.parametrize("t0_ns", [0.0, -4.0])
def test_top_zero_label_is_painted_below_the_caption(view, t0_ns):
    """Issue #7's two cases: `t0_ns = 0.0` (an active `time_zero` step; the
    "0" tick sits at the very top of the axis, where it used to print over
    "ns") and the fixture's -4.0 ("0" a little lower). Both the caption and
    the "0" label must paint, the label in its own 16-px band and the tick
    mark beside it -- hiding the label is not a fix for the collision."""
    v, rg = view
    v.set_axes(rg.n_traces, rg.n_samples, t0_ns, rg.dt_ns)
    shot = v.grab_image()
    r = v.image_rect()
    label, y = v._time_ticks(v.transform)[0]
    assert label == "0"
    yy = int(round(r.top() + y))
    assert _has_ink(shot, 0, r.left() - 6, 0, CAPTION_ROW)  # "ns"
    assert _has_ink(shot, 0, r.left() - 6, max(CAPTION_ROW, yy - 8), yy + 8)  # "0"
    assert _has_ink(shot, r.left() - 3, r.left() - 1, yy - 1, yy + 2)  # the mark


def test_distance_ticks_are_actually_rendered_at_the_bottom(view):
    v, rg = view
    shot = v.grab_image()
    r = v.image_rect()
    ticks = v._distance_ticks(v.transform)
    assert ticks  # non-empty: distance_along was provided by the fixture
    (_, x), (_, x_next) = ticks[1], ticks[2]  # skip the first, at the left edge
    y = r.bottom() + 2  # inside the 4-px tick mark, below the axis line

    def inked(px: int) -> bool:
        return QColor(shot.pixel(px, y)).red() < 150

    # Which pixel a fractional x lands on is Qt's choice, not this test's
    # (measured on one build: a tick at local x=208.8 drew at pixel 264,
    # truncating rather than rounding to 265), so the mark is looked for
    # within +/-1 px of `r.left() + x` (#20). Midway to the next tick there
    # must be no mark, so a mark drawn everywhere along the axis fails too.
    # The window does let through a tick misplaced by under a pixel (half
    # a trace here); placement itself is pinned by the `_distance_ticks`
    # value tests, so this one only proves the ticks are drawn there.
    tick_x = int(r.left() + x)
    assert any(inked(tick_x + dx) for dx in (-1, 0, 1))
    assert not inked(int(r.left() + (x + x_next) / 2))


def test_distance_ticks_fall_back_to_trace_ticks_without_distance_along(make_view):
    """I8: `_distance_ticks`'s no-distance branch (`return []`) survived
    all 18 tests because the `view` fixture always supplies
    `distance_along` -- nothing exercised this branch at all."""
    v = make_view()
    v.resize(VIEW_W, 300)
    v.set_axes(200, 128, -4.0, 0.5)  # no distance_along
    ticks = v._distance_ticks(v.transform)
    assert ticks  # "return []" would make this empty
    assert v._distance_unit_label() == "trace"


def test_distance_unit_label_reflects_whether_distance_is_set(view):
    """I8: `unit = "m" if self._distance is not None else "trace"` was a
    local variable in `_paint_axes`, invisible to any test except by
    reading rendered text pixel-by-pixel. Factored into
    `_distance_unit_label()` for the same reason as `_time_ticks`;
    `unit = ... "trace"` (pinned, ignoring `self._distance`) survived all
    18 tests."""
    v, rg = view
    assert v._distance_unit_label() == "m"  # fixture provides distance_along
    v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns)  # no distance_along this time
    assert v._distance_unit_label() == "trace"


def test_direction_arrow_reflects_set_direction(view):
    """I8: `arrow = "→" if self._direction == 1 else "←"` pinned to "→",
    and `set_direction()` becoming a no-op (`self._direction = direction`
    -> `= 1`), both survived all 18 tests -- Task 15 wires
    `set_direction(int(line.placement.direction))`, so a reversed line
    would render with the wrong arrow and nothing would notice."""
    v, rg = view
    assert v._direction_arrow() == "→"
    v.set_direction(-1)
    assert v._direction_arrow() == "←"


def test_set_axes_and_fit_emit_view_changed(make_view):
    """m9: `set_axes`/`fit` emitting `view_changed` was untested (both
    removals survive); only `zoom_at`'s emission is covered, via
    `test_wheel_zooms_about_the_cursor_and_emits_view_changed`."""
    v = make_view()
    v.resize(VIEW_W, 300)
    changed = []
    v.view_changed.connect(lambda: changed.append(1))
    v.set_axes(200, 128, -4.0, 0.5)
    assert len(changed) == 1
    v.fit()
    assert len(changed) == 2


def test_true_scale_matches_metres_across_and_down_and_emits_view_changed(view):
    v, rg = view
    v.set_velocity(VelocityModel.constant(0.1))
    v.zoom_at(2.0, 100.0, 100.0)
    changed = []
    v.view_changed.connect(lambda: changed.append(1))
    v.true_scale()
    assert len(changed) == 1
    t = v.transform
    lo, hi = t.trace_lo, t.trace_hi
    m_per_unit = abs(v.metres_at_trace_units(hi) - v.metres_at_trace_units(lo)) / (hi - lo)
    across = t.width / ((hi - lo) * m_per_unit)
    down = t.height / ((t.time_hi - t.time_lo) * 0.1 / 2)  # depth = 0.1 m/ns * ns / 2
    assert down == pytest.approx(across, rel=0.01)


def test_clear_resets_state_and_paints_safely(view):
    """m9: `clear()` was never called by any test at all."""
    v, rg = view
    v.set_cursor(5)
    v.set_selection(1, 2)
    v.set_picks([(1, 2.0)])
    v.clear()
    assert v.transform is None
    assert v._cursor == -1
    assert v._selection == (-1, -1)
    assert v._picks == []
    v.grab_image()  # must not raise


def test_resize_after_axes_are_set_updates_the_transform(make_view):
    """I5: mutating `resizeEvent`'s `self.transform =
    self.transform.resized(...)` to `pass` survived all 18 tests -- every
    existing fixture calls `resize()` *before* `set_axes`, so
    `self.transform` is still `None` at the only resize that ever happens
    in the whole suite, and the `if self.transform is not None:` branch
    never runs at all.

    Not cosmetic: a stale `transform.width` after a real resize (docking
    the view, then widening the window) scales every pointer x by the
    wrong factor. Measured by the reviewer: widening 800px -> 1000px
    (`image_rect().width()` 696 -> 896) makes a hover at local x=800 report
    trace 199 (`800/696*200`, clamped) using the stale width, instead of
    the correct 178 (`800/896*200`) the new width gives.
    """
    v = make_view()
    v.resize(VIEW_W, 300)
    v.show()
    v.set_axes(200, 128, -4.0, 0.5)  # transform now set, unlike every other fixture's resize
    assert v.transform.width == 696
    v.resize(VIEW_W + 200, 300)
    QApplication.processEvents()  # a resize on an unshown/unexposed widget can otherwise be queued
    assert v.transform.width == 896  # updated, not left at the stale 696
    assert (
        v.transform.trace_index_at(800) == 178
    )  # 800/896*200, not the stale 800/696*200 (229.9, clamped to 199)


@needs_real_data
def test_real_file_renders_at_full_resolution(make_view):
    h = read_header(REAL_DZT[0])
    rg = Radargram.from_profile(Profile(data=read_samples(REAL_DZT[0])[0], header=h))
    ri = RadargramImage(rg)
    assert (ri.image.width(), ri.image.height()) == (rg.n_traces, 512)
    v = make_view()
    v.resize(900, 320)
    v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns)
    v.set_image(ri.image)
    v.grab_image()


def test_the_slice_band_spans_the_windows_time_range(make_view):
    view = make_view()
    view.resize(400, 300)
    view.set_axes(n_traces=100, n_samples=200, t0_ns=0.0, dt_ns=0.5)
    view.set_slice_band(20.0, 30.0)
    bounds = view._slice_band_bounds(view.transform)
    assert bounds is not None
    y0, y1 = bounds
    assert y0 == pytest.approx(view.transform.y_of_time(20.0))
    assert y1 == pytest.approx(view.transform.y_of_time(30.0))
    assert y1 > y0


def test_a_single_level_window_still_draws_a_visible_band(make_view):
    """A one-level window averages a single sample and so has zero time
    extent -- which is the truth, and a zero-height rectangle no user can
    see. The data stays honest; the PAINTER enforces a floor."""
    view = make_view()
    view.resize(400, 300)
    view.set_axes(n_traces=100, n_samples=200, t0_ns=0.0, dt_ns=0.5)
    view.set_slice_band(20.0, 20.0)
    y0, y1 = view._slice_band_bounds(view.transform)
    assert y1 - y0 >= 2.0


def test_clearing_the_band_removes_it(make_view):
    view = make_view()
    view.resize(400, 300)
    view.set_axes(n_traces=100, n_samples=200, t0_ns=0.0, dt_ns=0.5)
    view.set_slice_band(20.0, 30.0)
    view.clear_slice_band()
    assert view._slice_band_bounds(view.transform) is None


def test_painting_with_a_band_raises_nothing(make_view):
    """paintEvent is a Qt-invoked virtual: an escaping exception leaves
    the QPainter bound to the widget and the NEXT repaint segfaults the
    process -- measured, not theorised (see the module docstring's C1)."""
    view = make_view()
    view.resize(400, 300)
    view.set_axes(n_traces=100, n_samples=200, t0_ns=0.0, dt_ns=0.5)
    view.set_slice_band(-50.0, 500.0)  # a window entirely outside the view
    view.grab_image()
    view.set_slice_band(20.0, 30.0)
    view.grab_image()


def test_the_band_is_actually_painted_under_the_picks(view):
    """Minor 2 (Task 5 review): the three tests above pin
    `_slice_band_bounds`'s arithmetic, but nothing proved
    `_paint_slice_band` draws a single pixel, and no test caught the band
    painting order swapped to sit OVER the picks instead of under them --
    confirmed directly: `_paint_slice_band` reduced to `return` on its
    first line, and the order swapped to after `_paint_picks`, each
    passed every one of the file's 566 pre-existing tests.

    Two assertions do both jobs in one render. The pick marker at (100,
    10.0) is drawn as an OPAQUE filled polygon (`_paint_picks`), so its
    interior colour is exactly `PICK_COLOUR` when nothing is drawn over
    it afterwards, and something visibly different (`SLICE_BAND_COLOUR`
    alpha-blended on top) when the band is painted after it instead of
    before. Measured directly with the mutation applied: the pick
    interior at `(pick_x, pick_y - 5)` reads `(224, 66, 27)` in the
    shipped order and `(197, 92, 70)` with the order swapped -- close
    enough to still look "pick-ish" to a loose colour-range check (which
    is exactly why the existing pick test does not catch this), but not
    equal, so an exact-colour comparison does.
    """
    v, rg = view
    v.set_picks([(100, 10.0)])
    r = v.image_rect()
    pick_x = int(round(r.left() + v.transform.x_of_trace(100.5)))
    pick_y = int(round(r.top() + v.transform.y_of_time(10.0))) - 5  # inside the marker's solid fill

    before = v.grab_image()
    pick_before = QColor(before.pixel(pick_x, pick_y))

    v.set_slice_band(8.0, 12.0)  # spans the pick's own two-way time
    after = v.grab_image()
    pick_after = QColor(after.pixel(pick_x, pick_y))

    # A point away from the pick, still inside the band's y-range: proves
    # the band actually changes pixels rather than painting nothing.
    band_probe_x = r.left() + 5
    band_probe_y = int(round(r.top() + v.transform.y_of_time(9.0)))
    assert QColor(before.pixel(band_probe_x, band_probe_y)) != QColor(
        after.pixel(band_probe_x, band_probe_y)
    ), "the band must actually change pixels, not paint nothing"
    # The pick, inside that same y-range, must read exactly the same --
    # proves the band sits UNDER it, not over it.
    assert pick_after == pick_before, PICK_COLOUR.name()


# ---- picking: only inside the radargram (M8) -------------------------------


def test_a_shift_click_outside_the_image_rect_is_not_a_pick(view):
    """M8 adopts `pick_requested`, so where it fires is now load bearing.
    The press handler runs for the whole widget, including the axis
    margins, and `ViewTransform.time_of_y` does not clamp -- a shift
    click on the time-axis labels reaches it with a negative local y and
    used to emit a pick at a time before the record starts.
    `session.picks.add_pick` clamps such a time into the record, which is
    exactly what would make the bad pick look plausible once written;
    refusing it here is what keeps it from being authored at all.

    MARGIN_LEFT is 56 and MARGIN_TOP is 8 (profile_view.py:42), so both
    out-of-rect points below are real widget coordinates, not clamped to
    zero.

    Final review, Minor 7: the guard in `mousePressEvent` is
    `0 <= x < width and 0 <= y < height`, and only the low side (negative
    x, negative y) had a test -- `x >= width`/`y >= height` is a
    beyond-spec addition (nothing in the plan asked for the right/bottom
    margins to refuse a pick too) with nothing else pinning it. Added a
    point in the right margin, `r.right() + 5`, alongside the pre-existing
    ones.
    """
    v, _rg = view
    picks = []
    v.pick_requested.connect(lambda t, ns: picks.append((t, ns)))
    r = v.image_rect()
    assert r.left() >= 10 and r.top() >= 5, "the margins must be wide enough to click in"

    # Inside the radargram: a pick.
    QTest.mouseClick(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        QPoint(r.left() + 10, r.top() + 10),
    )
    assert len(picks) == 1

    # In the left margin (the time axis), above the top edge, and in the
    # right margin (the depth axis): not picks.
    for pos in (
        QPoint(r.left() - 5, r.top() + 10),
        QPoint(r.left() + 10, r.top() - 5),
        QPoint(r.right() + 5, r.top() + 10),
    ):
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, pos)
    assert len(picks) == 1


def test_pick_mode_also_ignores_a_click_outside_the_radargram(view):
    """The same bound applies to the mode, not only to Shift+click --
    with pick mode on, the whole widget is a crosshair, so the margins
    are the easiest place to click by accident."""
    v, _rg = view
    picks = []
    v.pick_requested.connect(lambda t, ns: picks.append((t, ns)))
    v.set_pick_mode(True)
    r = v.image_rect()

    QTest.mouseClick(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() - 5, r.top() + 10),
    )
    assert picks == []

    QTest.mouseClick(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 10, r.top() + 10),
    )
    assert len(picks) == 1


# ---- the time-cutoff line ---------------------------------------------------
def _press_left(v, x, y):
    QTest.mousePress(
        v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x), int(y))
    )


def _release_left(v, x, y):
    QTest.mouseRelease(
        v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x), int(y))
    )


def _on_line(v, cutoff_ns=40.0):
    """Shows the line at `cutoff_ns` and returns (rect, transform, local line y)."""
    v.set_cutoff(cutoff_ns)
    r = v.image_rect()
    return r, v.transform, round(v._cutoff_y(v.transform))


def test_the_cutoff_line_sits_at_its_time(view):
    v, _ = view
    v.set_axes(100, 200, 0.0, 0.5)
    v.set_cutoff(40.0)
    t = v.transform
    assert v._cutoff_y(t) == pytest.approx(t.y_of_time(40.0))
    assert v.cutoff_ns == 40.0


def test_a_cutoff_past_the_record_is_drawn_at_its_bottom_edge(view):
    v, _ = view
    v.set_cutoff(1e6)
    t = v.transform
    assert v._cutoff_y(t) == pytest.approx(t.y_of_time(t.t_end))


def test_set_cutoff_none_hides_it_and_a_non_finite_one_is_logged(view, message_log):
    v, _ = view
    v.set_cutoff(40.0)
    v.set_cutoff(None)
    assert v._cutoff_y(v.transform) is None
    v.set_cutoff(float("nan"))
    assert v._cutoff_y(v.transform) is None
    assert len(message_log) == 1


def test_the_cutoff_dims_the_samples_below_it(view):
    v, _ = view
    black = QImage(200, 128, QImage.Format.Format_RGB32)
    black.fill(QColor(0, 0, 0))
    v.set_image(black)
    v.set_cutoff(30.0)
    shot = v.grab_image()
    r = v.image_rect()
    t = v.transform
    line = r.top() + round(t.y_of_time(30.0))
    x = r.left() + 20
    above = QColor(shot.pixel(x, line - 10)).value()
    below = QColor(shot.pixel(x, line + 10)).value()
    assert below > above
    assert QColor(shot.pixel(x, line)).red() >= 150


def test_a_start_handle_dims_above_and_tags_its_row(view):
    v, _ = view
    black = QImage(200, 128, QImage.Format.Format_RGB32)
    black.fill(QColor(0, 0, 0))
    v.set_image(black)
    v.set_axes(100, 200, 0.0, 0.5)
    t0 = v.transform.t0_ns
    v.set_cutoff(t0 + 60 * 0.5, kind="start")
    shot = v.grab_image()
    r = v.image_rect()
    t = v.transform
    line = r.top() + round(t.y_of_time(30.0))
    x = r.left() + 20
    above = QColor(shot.pixel(x, line - 10)).value()
    below = QColor(shot.pixel(x, line + 10)).value()
    assert above > below
    assert v._cutoff_text(t) == "Time zero \u00b7 sample 60"


def test_a_start_handle_snaps_to_row_tops_and_tags_the_drag(view):
    v, _ = view
    v.set_axes(100, 200, 0.0, 0.5)
    v.set_cutoff(10.0, kind="start")
    r = v.image_rect()
    t = v.transform
    y = round(t.y_of_time(10.0))
    got = []
    v.cutoff_dragged.connect(got.append)
    _press_left(v, r.left() + 30, r.top() + y)
    _send_move_while_pressed(v, QPoint(r.left() + 30, r.top() + y + 40))
    assert v.cutoff_ns == pytest.approx(t.snap_row(t.time_of_y(y + 40)))
    k = round(v.cutoff_ns / 0.5)
    assert 20 < k < 99
    assert v._cutoff_text(t) == f"sample {k} \u00b7 {v.cutoff_ns:.2f} ns"
    assert v._cutoff_text(t) == f"sample {k} \u00b7 {k * 0.5:.2f} ns"
    _release_left(v, r.left() + 30, r.top() + y + 40)
    assert got == [pytest.approx(v.cutoff_ns)]
    assert v._cutoff_text(t).startswith("Time zero")


def test_a_start_handle_dragged_off_either_edge_lands_on_row_0_and_the_last_row(view):
    """Review Focus 5, in the view itself: row 0 above and row n - 1 below
    (the end cutoff's snap would keep row 1 and reach t_end instead)."""
    v, _ = view
    v.set_axes(100, 200, 0.0, 0.5)
    t = v.transform
    r = v.image_rect()
    for target_y, want in (
        (-80, t.t0_ns),
        (t.height + 80, t.t0_ns + (t.n_samples - 1) * t.dt_ns),
    ):
        v.set_cutoff(10.0, kind="start")
        got = []
        v.cutoff_dragged.connect(got.append)
        y = round(t.y_of_time(10.0))
        _press_left(v, r.left() + 30, r.top() + y)
        _send_move_while_pressed(v, QPoint(r.left() + 30, r.top() + target_y))
        _release_left(v, r.left() + 30, r.top() + target_y)
        assert got == [pytest.approx(want)]
        assert v.cutoff_ns == pytest.approx(want)
        v.cutoff_dragged.disconnect(got.append)


def test_the_drag_tag_never_reads_minus_zero(view):
    """The relabelled line's own row is 0 ns up to float residue; the tag must
    not print it as -0.00. Here t0 + 53 * dt is -1.8e-15."""
    v, _ = view
    v.set_axes(100, 200, -11.4745, 0.2165)
    line = v.transform.t0_ns + 53 * v.transform.dt_ns
    assert line < 0 and f"{line:.2f}" == "-0.00"
    v.set_cutoff(line, kind="start")
    r = v.image_rect()
    y = round(v.transform.y_of_time(line))
    _press_left(v, r.left() + 30, r.top() + y)
    _send_move_while_pressed(v, QPoint(r.left() + 30, r.top() + y + 1))
    assert v._cutoff_text(v.transform) == "sample 53 \u00b7 0.00 ns"
    _release_left(v, r.left() + 30, r.top() + y + 1)


def test_an_unknown_cutoff_kind_hides_the_line_and_is_logged(view, message_log):
    v, _ = view
    v.set_cutoff(40.0)
    v.set_cutoff(40.0, kind="strat")
    assert v.cutoff_ns is None
    assert len(message_log) == 1


def test_set_cutoff_default_kind_is_still_the_end_cutoff(view):
    """Guard: the default kind is today's cutoff."""
    v, _ = view
    v.set_cutoff(40.0, kind="start")
    v.set_cutoff(40.0)
    assert v._cutoff_kind == "end"
    assert v._cutoff_text(v.transform) == cutoff_label(40.0, None)


def test_the_cutoff_label_stays_inside_the_image_near_its_top(view):
    """The label sits above the line, and the paint is clipped to the image.
    A line within the label's height of the top, which is where a "keep one
    sample" drag leaves it, would have its label clipped away: there it
    goes below the line instead."""
    v, _ = view
    r, t = v.image_rect(), v.transform
    v.set_cutoff(-4.0 + 0.5)  # one sample kept: the line 2 px below the top
    near_top = v._cutoff_label_rect(r, t)
    assert QRectF(r).contains(near_top)
    assert near_top.top() >= r.top() + t.y_of_time(-3.5)
    v.set_cutoff(40.0)
    mid = v._cutoff_label_rect(r, t)
    assert QRectF(r).contains(mid)
    assert mid.bottom() <= r.top() + t.y_of_time(40.0)


def test_the_cutoff_label_is_a_tag_sized_to_its_text(view):
    v, _ = view
    r, t = v.image_rect(), v.transform
    v.set_cutoff(40.0)
    tag = v._cutoff_label_rect(r, t)
    text = v.fontMetrics().horizontalAdvance(cutoff_label(40.0, None))
    assert text < tag.width() <= text + 16  # a few px of padding either side
    assert tag.right() == pytest.approx(r.right() - 3, abs=2)  # right-aligned
    v.set_cutoff(-4.0 + 0.5)
    assert QRectF(r).contains(v._cutoff_label_rect(r, t))


def test_a_tag_wider_than_the_image_keeps_its_left_edge_inside(view):
    v, _ = view
    v.set_cutoff(40.0)
    t = v.transform
    narrow = QRect(10, 5, 30, 100)
    tag = v._cutoff_label_rect(narrow, t)
    assert tag.left() >= narrow.left()


def test_the_cutoff_label_is_white_text_on_a_magenta_tag(view):
    v, _ = view
    black = QImage(200, 128, QImage.Format.Format_RGB32)
    black.fill(QColor(0, 0, 0))
    v.set_image(black)
    v.set_cutoff(60.0)
    shot = v.grab_image()
    r, t = v.image_rect(), v.transform
    tag = v._cutoff_label_rect(r, t)
    # Left padding strip: inside the tag, clear of the glyphs.
    px = QColor(shot.pixel(int(tag.left()) + 1, int(tag.center().y())))
    assert px.red() >= 150 and px.green() < 100


def test_the_label_names_the_time_and_the_depth():
    assert cutoff_label(40.0, None) == "40.0 ns"
    assert cutoff_label(40.0, VelocityModel.constant(0.08)) == "40.0 ns \u00b7 1.60 m"


def test_dragging_the_cutoff_emits_the_snapped_time_once_on_release(view):
    v, _ = view
    got, ranges, cleared = [], [], []
    v.cutoff_dragged.connect(got.append)
    v.range_selected.connect(lambda a, b: ranges.append((a, b)))
    v.selection_cleared.connect(lambda: cleared.append(1))
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + ly)
    y2 = round(t.y_of_time(20.3))
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() + y2))
    _release_left(v, r.left() + 100, r.top() + y2)
    assert got == [pytest.approx(t.snap_cutoff(t.time_of_y(y2)))]
    assert ranges == [] and cleared == []
    assert v.cutoff_ns == got[0]


def test_a_grab_released_where_it_began_emits_the_start_value(view):
    """Review Focus 5 (ruling R6): the grab zone is +-5 px, so most presses
    land off the line's own pixel. Here the press is 4.5 px below the line
    (two samples), the pointer wiggles 1 px and comes back. Snapping the
    line to the pointer moved it on the first move; the user meant nothing."""
    v, _ = view
    got = []
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v)
    x, y = r.left() + 100, r.top() + ly + 4
    _press_left(v, x, y)
    _send_move_while_pressed(v, QPoint(x, y + 1))
    assert v.cutoff_ns == 40.0
    _send_move_while_pressed(v, QPoint(x, y))
    _release_left(v, x, y)
    assert got == [40.0]


def test_a_wobble_inside_the_threshold_keeps_an_off_grid_value_exactly(view):
    """R6's threshold, not just its offset. A typed cutoff, or one carried
    onto this line by "Apply to grid", need not sit on this line's sample
    grid: 40.2 ns here. A 2-px tremor that ends where it ends (not back at
    the press) is still a click, so the line keeps 40.2; snapping it would
    give 40.5 and the release would write that."""
    v, _ = view
    got = []
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v, 40.2)
    x, y = r.left() + 100, r.top() + ly + 2
    _press_left(v, x, y)
    _send_move_while_pressed(v, QPoint(x, y + 2))
    _release_left(v, x, y + 2)
    assert got == [40.2]


def test_a_drag_from_off_the_line_moves_it_by_the_pointer_travel(view):
    """R6: the grab keeps the press-to-line offset. The line (40 ns) is at
    local y 181.5 (4.125 px/ns from -4 ns); the press is at 186, 4.5 px
    below it. Dragged up 40 px, the line belongs at 141.5 px, 30.30 ns,
    which snaps to 30.5. Snapping the pointer itself (146 px) gives 31.5."""
    v, _ = view
    got = []
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v)
    x, y = r.left() + 100, r.top() + ly + 4
    _press_left(v, x, y)
    _send_move_while_pressed(v, QPoint(x, y - 40))
    _release_left(v, x, y - 40)
    assert got == [30.5]


def test_dragging_above_the_record_keeps_one_sample(view):
    v, _ = view
    got = []
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + ly)
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() - 50))
    _release_left(v, r.left() + 100, r.top() - 50)
    assert got == [pytest.approx(-4.0 + 0.5)]


def test_a_press_away_from_the_line_still_selects_a_range(view):
    v, _ = view
    sel, got = [], []
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + 50)
    _send_move_while_pressed(v, QPoint(r.left() + 300, r.top() + 50))
    _release_left(v, r.left() + 300, r.top() + 50)
    assert sel == [(28, 86)]
    assert got == []


def test_pick_mode_wins_over_the_cutoff_grab(view):
    v, _ = view
    picks, got = [], []
    v.pick_requested.connect(lambda i, tm: picks.append((i, tm)))
    v.cutoff_dragged.connect(got.append)
    v.set_pick_mode(True)
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + ly)
    _release_left(v, r.left() + 100, r.top() + ly)
    assert len(picks) == 1
    assert got == []


def test_a_move_without_the_button_abandons_the_drag(view):
    v, _ = view
    got = []
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + ly)
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() + ly - 40))
    assert v.cutoff_ns != 40.0
    send_hover(v, QPoint(r.left() + 100, r.top() + ly - 40))
    assert v.cutoff_ns == 40.0
    _release_left(v, r.left() + 100, r.top() + ly - 40)
    assert got == []


def test_set_cutoff_during_a_drag_abandons_it(view):
    v, _ = view
    got = []
    v.cutoff_dragged.connect(got.append)
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + ly)
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() + ly - 40))
    v.set_cutoff(30.0)
    _release_left(v, r.left() + 100, r.top() + ly - 40)
    assert got == []
    assert v.cutoff_ns == 30.0


def test_hovering_the_line_shows_a_resize_cursor(view):
    v, _ = view
    r, t, ly = _on_line(v)
    send_hover(v, QPoint(r.left() + 100, r.top() + ly))
    assert v.cursor().shape() == Qt.CursorShape.SizeVerCursor
    send_hover(v, QPoint(r.left() + 100, r.top() + 50))
    assert v.cursor().shape() == Qt.CursorShape.ArrowCursor
    v.set_pick_mode(True)
    # Pick wins the press, so the line must not advertise a drag in pick mode.
    send_hover(v, QPoint(r.left() + 100, r.top() + ly))
    assert v.cursor().shape() == Qt.CursorShape.CrossCursor
    send_hover(v, QPoint(r.left() + 100, r.top() + 50))
    assert v.cursor().shape() == Qt.CursorShape.CrossCursor


def test_hovering_the_line_in_velocity_mode_keeps_the_crosshair(view):
    v, _ = view
    r, t, ly = _on_line(v)
    v.set_velocity_fit_mode(True)
    # The velocity click wins the press, so the line must not advertise a drag.
    send_hover(v, QPoint(r.left() + 100, r.top() + ly))
    assert v.cursor().shape() == Qt.CursorShape.CrossCursor
    send_hover(v, QPoint(r.left() + 100, r.top() + 50))
    assert v.cursor().shape() == Qt.CursorShape.CrossCursor


def test_clear_forgets_the_cutoff(view):
    v, _ = view
    v.set_cutoff(40.0)
    v.clear()
    assert v.cutoff_ns is None


def test_clear_puts_the_normal_cursor_back(view):
    """Hovering the line sets the resize cursor, and only another hover over
    the image resets it. With no line open there is none to come, so
    `clear()` resets it itself, to the cursor pick mode calls for."""
    v, _ = view
    r, t, ly = _on_line(v)
    send_hover(v, QPoint(r.left() + 100, r.top() + ly))
    assert v.cursor().shape() == Qt.CursorShape.SizeVerCursor
    v.clear()
    assert v.cursor().shape() == Qt.CursorShape.ArrowCursor
    v.set_pick_mode(True)
    v.clear()
    assert v.cursor().shape() == Qt.CursorShape.CrossCursor


def test_a_new_press_abandons_a_grab_whose_release_was_lost(view):
    v, _ = view
    got, sel = [], []
    v.cutoff_dragged.connect(got.append)
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    r, t, ly = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + ly)
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() + ly - 40))
    assert v.cutoff_ns != 40.0
    # No release, no button-less move: a second press arrives far from the line.
    _press_left(v, r.left() + 100, r.top() + 50)
    assert v.cutoff_ns == 40.0
    _send_move_while_pressed(v, QPoint(r.left() + 300, r.top() + 50))
    _release_left(v, r.left() + 300, r.top() + 50)
    assert got == []
    assert v.cutoff_ns == 40.0
    assert sel == [(28, 86)]


# ---- a reversed line on the grid ruler (#67) ----------------------------------
LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
NO_MOD = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
D = 4.0 - np.arange(200) / 60.0  # a reversed line, walked from 4 m
R = Ruler("A", "y", -1.0, 5.0)


def _local(v, x, y):
    r = v.image_rect()
    return QPoint(round(r.left() + x), round(r.top() + y))


@pytest.fixture
def ruled(make_view):
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    rg = _rg()
    v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns, distance_along=D, ruler=R)
    img = QImage(200, 128, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    for x in range(100):
        for y in range(128):
            img.setPixelColor(x, y, QColor(255, 255, 255))
    v.set_image(img)
    return v


def test_a_ruled_reversed_line_is_mirrored_on_its_bounds(ruled):
    v = ruled
    assert v.ruler == R and v.transform.mirrored
    assert (v.transform.trace_lo, v.transform.trace_hi) == pytest.approx((-59.5, 300.5))


def test_the_mirrored_image_puts_the_last_trace_on_the_left(ruled):
    v = ruled
    shot = v.grab_image()
    r = v.image_rect()
    t = v.transform
    mid_y = r.top() + 130
    assert (
        QColor(shot.pixel(int(r.left() + t.x_of_trace(190.5)), mid_y)).red() < 60
    )  # trace 190: black
    assert (
        QColor(shot.pixel(int(r.left() + t.x_of_trace(5.5)), mid_y)).red() > 200
    )  # trace 5: white
    run = [QColor(shot.pixel(r.left() + 20 + i, mid_y)) for i in range(30)]
    assert all(c in (BACKGROUND, NO_DATA_HATCH) for c in run)
    assert NO_DATA_HATCH in run  # the hatch is painted, not just the background


def test_cursor_picks_and_selection_sit_on_their_traces_when_mirrored(ruled):
    v = ruled
    t = v.transform
    v.set_picks([(10, 0.0)])
    ((px, _),) = v._pick_positions(t)
    assert t.x_of_trace(11) < px < t.x_of_trace(10)
    v.set_selection(10, 20)
    assert v._selection_bounds(t) == pytest.approx((t.x_of_trace(21), t.x_of_trace(10)))


def test_hover_reports_the_trace_under_the_pointer_and_nothing_over_blank_space(ruled):
    v = ruled
    heard = []
    v.trace_hovered.connect(heard.append)
    send_hover(v, _local(v, v.transform.x_of_trace(150.5), 100))
    send_hover(v, _local(v, 40, 100))
    assert heard == [150]


def test_picks_and_velocity_clicks_in_blank_space_do_nothing(ruled):
    v = ruled
    picks, points = [], []
    v.pick_requested.connect(lambda tr, ns: picks.append(tr))
    v.velocity_point_requested.connect(lambda tr, ns: points.append(tr))
    QTest.mouseClick(v, LEFT, SHIFT, _local(v, 40, 100))
    QTest.mouseClick(v, LEFT, SHIFT, _local(v, v.transform.x_of_trace(42.5), 100))
    v.set_velocity_fit_mode(True)
    QTest.mouseClick(v, LEFT, NO_MOD, _local(v, 40, 100))
    QTest.mouseClick(v, LEFT, NO_MOD, _local(v, v.transform.x_of_trace(42.5), 100))
    assert picks == [42] and points == [42]


def test_a_right_click_discards_the_fit_point_under_it_when_mirrored(ruled):
    v = ruled
    gone = []
    v.velocity_point_discarded.connect(gone.append)
    v.set_velocity_fit_mode(True)
    v.set_velocity_fit([(20, 10.0), (150, 10.0)], [])
    t = v.transform
    QTest.mouseClick(v, RIGHT, NO_MOD, _local(v, t.x_of_trace(150.5), t.y_of_time(10.0)))
    assert gone == [1]


def test_a_drag_off_the_end_stops_at_the_last_trace(ruled):
    v = ruled
    got = []
    v.range_selected.connect(lambda a, b: got.append((a, b)))
    QTest.mousePress(v, LEFT, NO_MOD, _local(v, v.transform.x_of_trace(150.5), 100))
    _send_move_while_pressed(v, _local(v, 40, 100))  # left of the data = past trace 199
    QTest.mouseRelease(v, LEFT, NO_MOD, _local(v, 40, 100))
    assert got == [(150, 199)]


def test_a_drag_across_only_blank_space_clears_like_a_click(ruled):
    v = ruled
    v.set_selection(10, 20)
    got, cleared = [], []
    v.range_selected.connect(lambda a, b: got.append((a, b)))
    v.selection_cleared.connect(lambda: cleared.append(1))
    QTest.mousePress(v, LEFT, NO_MOD, _local(v, 20, 100))
    _send_move_while_pressed(v, _local(v, 120, 100))
    QTest.mouseRelease(v, LEFT, NO_MOD, _local(v, 120, 100))
    assert got == [] and cleared == [1] and v._selection == (-1, -1)


def test_wheel_and_middle_drag_follow_the_pointer_when_mirrored(ruled):
    v = ruled
    x = v.transform.x_of_trace(100.0)
    before, span = v.transform.trace_of_x(x), v.transform.trace_hi - v.transform.trace_lo
    pos = QPointF(_local(v, x, 100))
    ev = QWheelEvent(
        pos,
        pos,
        QPoint(0, 0),
        QPoint(0, 120),  # one notch in
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(v, ev)
    assert v.transform.trace_of_x(x) == pytest.approx(before, abs=0.5)
    assert v.transform.trace_hi - v.transform.trace_lo < span
    start = v.transform.x_of_trace(100.0)
    QTest.mousePress(v, Qt.MouseButton.MiddleButton, NO_MOD, _local(v, start, 100))
    _send_move_while_pressed(v, _local(v, start - 50, 100), held_button=Qt.MouseButton.MiddleButton)
    QTest.mouseRelease(v, Qt.MouseButton.MiddleButton, NO_MOD, _local(v, start - 50, 100))
    assert v.transform.x_of_trace(100.0) == pytest.approx(start - 50, abs=1.0)


def test_fit_and_true_scale_keep_the_ruler_and_the_mirror(ruled):
    v = ruled
    r = v.image_rect()
    v.zoom_at(4.0, r.width() / 2, r.height() / 2)
    v.fit()
    assert v.transform.mirrored and (v.transform.trace_lo, v.transform.trace_hi) == pytest.approx(
        (-59.5, 300.5)
    )
    # A ruler wider than the panel, zoomed in, so true scale moves the window.
    # Mirrored, the ruler and the mirror stay.
    rg = _rg()
    v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns, D, Ruler("A", "y", -12.0, 16.0))
    v.set_velocity(VelocityModel.constant(0.1))
    v.zoom_at(8.0, r.width() / 2, r.height() / 2)
    assert v.can_true_scale()
    before = v.transform
    v.true_scale()
    t = v.transform
    assert t.mirrored and v.ruler == Ruler("A", "y", -12.0, 16.0)
    assert t.bounds == before.bounds
    assert (t.time_lo, t.time_hi) != (before.time_lo, before.time_hi)


def test_true_scale_needs_a_velocity_and_metres_and_a_nonzero_span(make_view):
    v = make_view()
    v.set_axes(200, 128, -4.0, 0.5)  # no distance, no velocity
    assert v.metres_at_trace_units(10.0) is None and v.trace_units_at_metres(1.0) is None
    assert not v.can_true_scale()
    v.set_velocity(VelocityModel.constant(0.1))
    assert not v.can_true_scale()  # still no metres
    v.set_axes(200, 128, -4.0, 0.5, distance_along=np.zeros(200))  # a constant distance
    v.set_velocity(VelocityModel.constant(0.1))
    assert not v.can_true_scale()
    before = v.transform
    v.true_scale()  # must not raise
    assert v.transform == before


def test_distance_ticks_rise_left_to_right_across_blank_space(ruled):
    v = ruled
    t = v.transform
    ticks = v._distance_ticks(t)
    values = [float(label) for label, _ in ticks]
    xs = [x for _, x in ticks]
    assert values == sorted(values) and xs == sorted(xs)
    assert values[0] <= -0.5 and values[-1] >= 4.5  # ticks over the blank space at both ends
    _label, x = next((lb, x) for lb, x in ticks if float(lb) == 2.0)
    assert x == pytest.approx(t.x_of_trace(trace_units_at(D, 2.0)))


def test_window_m_round_trips_and_emits_view_changed(ruled):
    v = ruled
    changed = []
    v.view_changed.connect(lambda: changed.append(1))
    v.set_window_m(1.0, 2.0, v.transform.time_lo, v.transform.time_hi)
    assert v.window_m() == pytest.approx((1.0, 2.0)) and changed


def test_the_caption_names_grid_metres_and_the_walking_direction(ruled, view):
    ruled.set_direction(-1)
    assert ruled._distance_caption() == "m along grid · walked ←"
    plain, _ = view
    assert plain._distance_caption() == "m along line →"


def test_the_cutoff_can_be_dragged_from_blank_space(ruled):
    v = ruled
    got = []
    v.cutoff_dragged.connect(got.append)
    v.set_cutoff(40.0)
    y = round(v._cutoff_y(v.transform))
    start = v.cutoff_ns
    QTest.mousePress(v, LEFT, NO_MOD, _local(v, 40, y))
    _send_move_while_pressed(v, _local(v, 40, y - 30))
    QTest.mouseRelease(v, LEFT, NO_MOD, _local(v, 40, y - 30))
    assert len(got) == 1 and got[0] < start


def test_a_window_entirely_in_blank_space_paints_without_error(ruled, monkeypatch):
    v = ruled
    logged = []
    monkeypatch.setattr(profile_view_module, "_log", lambda *a, **k: logged.append(a))
    v.set_window_m(-0.9, -0.5, v.transform.time_lo, v.transform.time_hi)
    v.grab_image()
    assert logged == [] and v.transform.source_rect()[2] == 0.0


def test_set_axes_drops_a_ruler_without_a_distance(make_view):
    v = make_view()
    v.resize(VIEW_W, 300)
    v.set_axes(200, 128, -4.0, 0.5, None, R)
    assert v.ruler is None and not v.transform.mirrored and v.transform.bounds is None


def test_a_one_trace_line_with_a_distance_paints_its_axes_without_error(make_view, monkeypatch):
    v = make_view()
    v.resize(VIEW_W, 300)
    v.show()
    logged = []
    monkeypatch.setattr(profile_view_module, "_log", lambda *a, **k: logged.append(a))
    v.set_axes(1, 128, -4.0, 0.5, np.array([2.0]))
    assert v._distance_ticks(v.transform) == []
    v.grab_image()
    assert logged == []


def test_a_constant_distance_axis_drops_the_ruler_instead_of_raising(make_view):
    from nsgeo_qgis.ui.ruler import Ruler

    v = make_view()
    v.set_axes(30, 64, 0.0, 1.0, np.full(30, 2.0), Ruler("A", "y", 0.0, 11.0))
    assert v.ruler is None
    t = v.transform
    assert (t.trace_lo, t.trace_hi) == (0.0, 30.0)


def test_fit_width_and_fit_height_emit_view_changed_once(view):
    v, _ = view
    r = v.image_rect()
    v.zoom_at(4.0, r.width() / 2, r.height() / 2)
    seen = []
    v.view_changed.connect(lambda: seen.append(1))
    v.fit_width()
    assert len(seen) == 1
    v.fit_height()
    assert len(seen) == 2


def test_the_metre_helpers_are_the_only_road(view, monkeypatch):
    v, rg = view
    calls = []
    real = ProfileView.metres_at_trace_units
    monkeypatch.setattr(
        ProfileView, "metres_at_trace_units", lambda self, u: (calls.append(u), real(self, u))[1]
    )
    v.grab_image()
    assert calls  # the distance ticks went through it


def test_the_metre_helpers_decide_the_outputs_not_just_the_calls(make_view, monkeypatch):
    """Spec 3.1: the ticks, the ruler's bounds (what Fit and Fit width show) and
    `window_m` all follow the pair. A pair that scales metres by 2 moves them."""

    def fresh():
        v = make_view()
        v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
        v.show()
        rg = _rg()
        v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns, distance_along=D, ruler=R)
        return v

    plain = fresh()
    plain_ticks = [text for text, _ in plain._distance_ticks(plain.transform)]
    real_m, real_t = ProfileView.metres_at_trace_units, ProfileView.trace_units_at_metres
    monkeypatch.setattr(ProfileView, "metres_at_trace_units", lambda s, u: 2.0 * real_m(s, u))
    monkeypatch.setattr(ProfileView, "trace_units_at_metres", lambda s, m: real_t(s, m / 2.0))
    v = fresh()
    expected = sorted(float(real_t(v, m / 2.0)) for m in (R.lo_m, R.hi_m))
    assert v.transform.trace_bounds == pytest.approx(tuple(expected))
    assert v.transform.trace_bounds != pytest.approx(plain.transform.trace_bounds)
    assert [text for text, _ in v._distance_ticks(plain.transform)] != plain_ticks
    ends = sorted(2.0 * float(real_m(v, u)) for u in (v.transform.trace_lo, v.transform.trace_hi))
    assert v.window_m() == pytest.approx(tuple(ends))


def test_the_metre_helpers_carry_the_held_window(ruled, monkeypatch):
    v = ruled
    fwd, back = [], []
    real_m, real_t = ProfileView.metres_at_trace_units, ProfileView.trace_units_at_metres
    monkeypatch.setattr(
        ProfileView, "metres_at_trace_units", lambda self, u: (fwd.append(u), real_m(self, u))[1]
    )
    monkeypatch.setattr(
        ProfileView, "trace_units_at_metres", lambda self, m: (back.append(m), real_t(self, m))[1]
    )
    lo, hi = v.window_m()
    v.set_window_m(lo + 0.5, hi - 0.5, v.transform.time_lo, v.transform.time_hi)
    assert fwd and back  # window_m and set_window_m both went through the pair


def test_true_scale_is_off_where_the_metre_span_is_not_finite(make_view):
    v = make_view()
    v.set_axes(200, 128, -4.0, 0.5, distance_along=np.r_[np.arange(199.0), np.inf] / 60.0)
    v.set_velocity(VelocityModel.constant(0.1))
    with np.errstate(invalid="ignore"):  # inf - inf in the ruler's extrapolation
        assert not v.can_true_scale()
        before = v.transform
        v.true_scale()
    assert v.transform == before


def _sampled(make_view):
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    v.set_axes(200, 128, 0.0, 0.25, distance_along=np.arange(200) / 60.0)
    v.set_velocity(VelocityModel.constant(0.1))
    return v


def _imaged(make_view):
    """`_sampled` with a picture up: the read-out only shows over an image."""
    v = _sampled(make_view)
    img = QImage(200, 128, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    v.set_image(img)
    return v


def _click(v, button, pos):
    QTest.mousePress(v, button, Qt.KeyboardModifier.NoModifier, pos)
    QTest.mouseRelease(v, button, Qt.KeyboardModifier.NoModifier, pos)


def test_an_axis_in_samples_ticks_row_centres(make_view):
    v = _sampled(make_view)
    v.set_axis_units("sample", "m")
    ticks = v._axis_ticks("sample", v.transform)
    # nice_ticks(-0.5, 127.5) steps by 50 at the default target of 6
    assert [label for label, _ in ticks] == ["0", "50", "100"]
    assert ticks[1][1] == pytest.approx(v.transform.y_of_time(50.5 * 0.25))


def test_each_side_takes_each_unit(make_view):
    v = _sampled(make_view)
    for left in AXIS_UNITS:
        for right in AXIS_UNITS:
            v.set_axis_units(left, right)
            assert v.axis_units == (left, right)
            v.grab_image()  # paints without raising


def test_a_unit_outside_the_three_is_refused(make_view):
    v = _sampled(make_view)
    with pytest.raises(ValueError):
        v.set_axis_units("feet", "m")
    assert v.axis_units == ("ns", "m")


def test_depth_is_blank_without_a_velocity(make_view):
    v = _sampled(make_view)
    v.set_velocity(None)
    assert not v.has_velocity
    assert v._axis_ticks("m", v.transform) == []


def test_depth_ticks_start_at_zero_on_a_shifted_clock(make_view):
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    v.set_axes(200, 128, -10.0, 0.25)  # depths would span [-0.5, 1.1]
    v.set_velocity(VelocityModel.constant(0.1))
    ticks = v._axis_ticks("m", v.transform)
    assert [label for label, _ in ticks] == ["0", "0.2", "0.4", "0.6", "0.8", "1"]
    # no depth is drawn above time 0
    assert min(y for _, y in ticks) >= v.transform.y_of_time(0.0) - 1e-6


def test_the_strips_are_the_margins_beside_the_image(make_view):
    v = _sampled(make_view)
    w, h = v.transform.width, v.transform.height
    assert v.axis_strip_at(-5, 50) == "left"
    assert v.axis_strip_at(w + 5, 50) == "right"
    assert v.axis_strip_at(-5, -MARGIN_TOP) == "left"
    assert v.axis_strip_at(w, h - 1) == "right"
    assert v.axis_strip_at(-1, h) is None
    assert v.axis_strip_at(-1, -MARGIN_TOP - 1) is None
    assert v.axis_strip_at(0, 50) is None
    assert v.axis_strip_at(w - 1, 50) is None
    assert v.axis_strip_at(50, h + 5) is None


def test_a_press_on_an_axis_strip_asks_for_its_menu_and_keeps_the_selection(make_view):
    v = _sampled(make_view)
    v.set_selection(10, 40)
    got = []
    v.axis_menu_requested.connect(lambda side, pos: got.append(side))
    _click(v, Qt.MouseButton.LeftButton, QPoint(10, MARGIN_TOP + 50))
    QTest.mousePress(
        v,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(v.width() - 10, MARGIN_TOP + 50),
    )
    QTest.mouseRelease(
        v,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(v.width() - 10, MARGIN_TOP + 50),
    )
    assert got == ["left", "right"]
    assert v._selection == (10, 40)


def test_a_strip_press_in_velocity_mode_opens_the_menu_and_starts_no_gesture(make_view):
    """Guard (spec 4.6): passes on the code as it stands; pins it before the
    next plan edits `_handle_mouse_press`."""
    v = _sampled(make_view)
    v.set_velocity_fit_mode(True)
    menus, points, boxes = [], [], []
    v.axis_menu_requested.connect(lambda side, pos: menus.append(side))
    v.velocity_point_requested.connect(lambda tr, ns: points.append(tr))
    v.velocity_box_drawn.connect(lambda *a: boxes.append(a))
    QTest.mousePress(
        v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, MARGIN_TOP + 50)
    )
    assert menus == ["left"]
    assert v.velocity_box_rect() is None
    QTest.mouseRelease(
        v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, MARGIN_TOP + 50)
    )
    assert points == [] and boxes == []


def test_a_right_click_in_the_image_in_velocity_mode_still_discards_a_point(make_view):
    """Guard (spec 4.6): passes on the code as it stands."""
    v = _sampled(make_view)
    v.set_velocity_fit_mode(True)
    v.set_velocity_fit([(100, 10.0)], [])
    menus, gone = [], []
    v.axis_menu_requested.connect(lambda side, pos: menus.append(side))
    v.velocity_point_discarded.connect(gone.append)
    t, r = v.transform, v.image_rect()
    _click(
        v,
        Qt.MouseButton.RightButton,
        QPoint(int(r.left() + t.x_of_trace(100.5)), int(r.top() + t.y_of_time(10.0))),
    )
    assert gone == [0] and menus == []


def test_a_strip_press_in_pick_mode_opens_the_menu_and_requests_no_pick(make_view):
    """Guard (spec 4.6): passes on the code as it stands."""
    v = _sampled(make_view)
    v.set_pick_mode(True)
    menus, picks = [], []
    v.axis_menu_requested.connect(lambda side, pos: menus.append(side))
    v.pick_requested.connect(lambda tr, ns: picks.append(tr))
    _click(v, Qt.MouseButton.LeftButton, QPoint(v.width() - 10, MARGIN_TOP + 50))
    assert menus == ["right"] and picks == []


def test_a_press_on_the_bottom_axis_still_clears_the_selection(make_view):
    v = _sampled(make_view)
    v.set_selection(10, 40)
    got = []
    v.axis_menu_requested.connect(lambda side, pos: got.append(side))
    _click(v, Qt.MouseButton.LeftButton, QPoint(MARGIN_LEFT + 100, v.height() - 10))
    assert v._selection == (-1, -1)
    assert got == []


# ---- the cursor read-out (#11) -------------------------------------------------
def _hover_at(v, trace, sample):
    t, r = v.transform, v.image_rect()
    x = int(r.left() + t.x_of_trace(trace + 0.5))
    y = int(r.top() + t.y_of_time(v.transform.t0_ns + (sample + 0.5) * 0.25))
    send_hover(v, QPoint(x, y))


def test_the_readout_is_empty_while_there_is_no_image(make_view):
    v = _sampled(make_view)
    assert v._image is None  # "loading..."
    r = v.image_rect()
    send_hover(v, QPoint(r.left() + r.width() // 2, r.top() + r.height() // 2))
    assert v.readout_text() == ""


def test_the_readout_reads_the_sample_under_the_pointer(make_view):
    v = _imaged(make_view)
    _hover_at(v, 100, 40)
    assert v.readout_text() == "1.67 m along (trace 100) \u00b7 10.00 ns \u00b7 0.50 m deep"


def test_the_readout_follows_the_axis_units(make_view):
    v = _imaged(make_view)
    v.set_axis_units("sample", "m")
    _hover_at(v, 100, 40)
    assert v.readout_text() == "1.67 m along (trace 100) \u00b7 sample 40 \u00b7 0.50 m deep"
    v.set_axis_units("ns", "ns")
    _hover_at(v, 100, 40)
    assert v.readout_text() == "1.67 m along (trace 100) \u00b7 10.00 ns"


def test_the_readout_without_metres_or_velocity(make_view):
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    v.set_axes(200, 128, 0.0, 0.25)
    v.set_image(QImage(200, 128, QImage.Format.Format_RGB32))
    _hover_at(v, 100, 40)
    assert v.readout_text() == "trace 100 \u00b7 10.00 ns"


def test_the_readout_leaves_depth_out_above_zero(make_view):
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    v.set_axes(200, 128, -2.0, 0.25, distance_along=np.arange(200) / 60.0)
    v.set_image(QImage(200, 128, QImage.Format.Format_RGB32))
    v.set_velocity(VelocityModel.constant(0.1))
    t, r = v.transform, v.image_rect()
    send_hover(
        v,
        QPoint(int(r.left() + t.x_of_trace(100.5)), int(r.top() + t.y_of_time(-2.0 + 4.5 * 0.25))),
    )
    assert v.readout_text() == "1.67 m along (trace 100) \u00b7 -1.00 ns"


def test_the_readout_clears_off_the_image(make_view):
    v = _imaged(make_view)
    _hover_at(v, 100, 40)
    assert v.readout_text() != ""
    send_hover(v, QPoint(5, MARGIN_TOP + 40))  # the left axis strip
    assert v.readout_text() == ""
    # Over an image column but outside the image: `sample_index_at` would clamp.
    for y in (v.height() - 10, 5):
        _hover_at(v, 100, 40)
        assert v.readout_text() != ""
        send_hover(v, QPoint(MARGIN_LEFT + 100, y))
        assert v.readout_text() == ""


def test_the_readout_is_painted_and_clears_when_the_pointer_leaves(make_view, message_log):
    v = _imaged(make_view)

    def strip_has_ink():
        shot, r = v.grab_image(), v.image_rect()
        bg = BACKGROUND.rgb()
        x0 = r.right() - 150
        return any(
            shot.pixel(x, y) != bg
            for x in range(x0, r.right())
            for y in range(MARGIN_TOP // 2 - 4, MARGIN_TOP // 2 + 4)
        )

    assert not strip_has_ink()
    _hover_at(v, 100, 40)
    assert v.readout_text() != ""
    assert strip_has_ink()
    QApplication.sendEvent(v, QEvent(QEvent.Type.Leave))
    assert v.readout_text() == ""
    assert not strip_has_ink()
    assert not any("could not paint the profile view" in m for m in message_log)


def test_the_readout_is_empty_after_the_view_shrinks(make_view):
    v = _imaged(make_view)
    r = v.image_rect()
    send_hover(v, QPoint(r.right() - 5, r.bottom() - 5))
    assert v.readout_text() != ""
    v.resize(VIEW_W, 150)
    assert v.readout_text() == ""


def test_a_mirrored_line_reads_its_own_metres(ruled):
    v = ruled
    t, r = v.transform, v.image_rect()
    for i in (10, 11, 150):
        send_hover(v, QPoint(round(r.left() + t.x_of_trace(i + 0.5)), int(r.top() + 30)))
        text = v.readout_text()
        assert text.startswith(f"{D[i]:.2f} m along (trace {i})")
        # half a trace (1/120 m) is under the 2 dp rounding step, so also check the
        # unrounded value through a finer helper: the pair must be asked at i + 0.5
        assert float(v.metres_at_trace_units(i + 0.5)) == pytest.approx(D[i], abs=1e-9)


def test_the_readout_takes_its_metres_from_the_helper_pair(make_view, monkeypatch):
    v = _imaged(make_view)
    monkeypatch.setattr(ProfileView, "metres_at_trace_units", lambda self, u: np.asarray(42.0))
    _hover_at(v, 100, 40)
    assert v.readout_text().startswith("42.00 m along")


def _drag_traces(v, a, b, *, release=True):
    """Presses on trace `a`'s centre and moves to trace `b`'s; releases unless told not to."""
    t, r = v.transform, v.image_rect()
    y = int(r.top() + 30)
    xa = round(r.left() + t.x_of_trace(a + 0.5))
    xb = round(r.left() + t.x_of_trace(b + 0.5))
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(xa, y))
    _send_move_while_pressed(v, QPoint(xb, y))
    if release:
        QTest.mouseRelease(
            v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(xb, y)
        )


def test_the_readout_shows_the_selections_length_while_dragging(make_view):
    # W5. Traces are 0-based, as in the pointer read-out ("trace 100").
    v = _imaged(make_view)
    _drag_traces(v, 20, 80, release=False)
    assert v._selection == (20, 80)
    assert v.readout_text() == "1.00 m selected (trace 20\u201380)"


def test_the_selection_length_stays_while_the_drag_leaves_the_image(make_view):
    """Plan C final review I1: the pointer past the image edge (or up in the top
    strip) clears the hover, but the drag goes on, so its length still reads."""
    v = _imaged(make_view)
    t, r = v.transform, v.image_rect()
    y = int(r.top() + 30)
    xa = round(r.left() + t.x_of_trace(20 + 0.5))
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(xa, y))
    out = QPoint(int(r.right()) + 15, y)
    _send_move_while_pressed(v, out)
    assert v._hover is None
    a, b = v._selection
    assert a == 20 and b > 20
    assert v.readout_text().endswith(f"m selected (trace {a}\u2013{b})")
    assert v.readout_text() != ""
    xin = round(r.left() + t.x_of_trace(77 + 0.5))
    _send_move_while_pressed(v, QPoint(xin, y))
    _send_move_while_pressed(v, QPoint(xin, int(r.top()) - 5))  # up into the top strip
    assert v._hover is None
    a, b = v._selection
    assert v.readout_text().endswith(f"m selected (trace {a}\u2013{b})")
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, out)
    assert v.readout_text() == ""


def test_releasing_a_drag_repaints_the_readout_strip(make_view, monkeypatch):
    """Plan C final review M1: nothing echoes a selection back for an identical
    range, so the release itself must repaint the strip the length was drawn in."""
    v = _imaged(make_view)
    _drag_traces(v, 20, 80, release=False)
    seen = []
    real = ProfileView.update
    monkeypatch.setattr(ProfileView, "update", lambda self, *a: (seen.append(a), real(self, *a))[1])
    t, r = v.transform, v.image_rect()
    xb = round(r.left() + t.x_of_trace(80 + 0.5))
    QTest.mouseRelease(
        v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(xb, int(r.top() + 30))
    )
    assert any(a and a[0] == QRect(0, 0, v.width(), MARGIN_TOP) for a in seen)


def test_the_readout_returns_to_the_cursor_on_release(make_view):
    v = _imaged(make_view)
    _drag_traces(v, 20, 80)
    assert " selected " not in v.readout_text()
    assert v.readout_text().startswith("1.33 m along (trace 80)")


def test_the_selection_readout_without_metres_counts_traces(make_view):
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    v.set_axes(200, 128, 0.0, 0.25)
    v.set_image(QImage(200, 128, QImage.Format.Format_RGB32))
    _drag_traces(v, 20, 80, release=False)
    assert v._selection == (20, 80)
    assert v.readout_text() == "61 traces selected (trace 20\u201380)"


def test_a_mirrored_line_reads_its_own_selected_metres(ruled):
    v = ruled
    _drag_traces(v, 20, 80, release=False)
    assert v._selection == (20, 80)
    assert v.readout_text() == "1.00 m selected (trace 20\u201380)"  # absolute, though D falls


def test_the_selection_readout_takes_its_metres_from_the_helper_pair(make_view, monkeypatch):
    v = _imaged(make_view)
    monkeypatch.setattr(
        ProfileView, "metres_at_trace_units", lambda self, u: np.asarray(2.0 * float(u))
    )
    _drag_traces(v, 20, 80, release=False)
    assert v.readout_text() == "120.00 m selected (trace 20\u201380)"


def test_a_selection_set_without_a_drag_leaves_the_readout_alone(make_view):
    v = _imaged(make_view)
    _hover_at(v, 100, 40)
    before = v.readout_text()
    v.set_selection(20, 80)
    assert v.readout_text() == before
    assert " selected " not in before


def test_set_axes_refuses_a_non_finite_clock_and_changes_nothing(view):
    v, rg = view
    before = (v.transform, v._distance, v.ruler)
    v.set_axes(
        rg.n_traces,
        rg.n_samples,
        float("nan"),
        rg.dt_ns,
        distance_along=np.arange(rg.n_traces) / 30.0,
    )
    assert (v.transform, v._distance, v.ruler) == before
    v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, float("inf"))
    assert (v.transform, v._distance, v.ruler) == before


# ---- M17c (#134): a GPS line at true distance -----------------------------
def _axis_view(make_view, distance, n_samples=128):
    """A view on a trace axis over `distance`, its image a strong band on noise."""
    from nsgeo_qgis.ui.trace_axis import TraceAxis

    n = len(distance)
    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    rg = _rg(n, n_samples)
    v.set_axes(
        n,
        rg.n_samples,
        rg.t0_ns,
        rg.dt_ns,
        distance_along=distance,
        axis=TraceAxis.from_distance(distance),
    )
    v.set_image(RadargramImage(rg).image)
    return v, rg


def _with_a_gap():
    d = np.arange(200) * 0.1
    d[100:] += 1.0  # a 1.1 m step after trace 99: one gap
    return d


def _with_a_lift():
    d = np.concatenate([np.arange(100) * 0.1, [12.0], 14.0 + np.arange(99) * 0.1])
    return d  # trace 100 sits alone between two gaps


def test_a_gap_is_hatched_and_the_traces_sit_at_their_distance(make_view):
    v, rg = _axis_view(make_view, _with_a_gap())
    t = v.transform
    shot = v.grab_image()
    r = v.image_rect()
    empty = {BACKGROUND.rgb(), NO_DATA_HATCH.rgb()}
    # the gap runs 9.95 .. 10.95 m: its middle shows no radargram
    gx = int(t.x_of_walk(10.45))
    gap_px = {
        QColor(shot.pixel(r.left() + gx + dx, r.top() + dy)).rgb()
        for dx in range(-3, 4)
        for dy in range(10, 250)
    }
    assert gap_px <= empty
    # a drawn trace beside it is the radargram
    dx = int(t.x_of_trace(50.5))
    drawn = {QColor(shot.pixel(r.left() + dx, r.top() + dy)).rgb() for dy in range(10, 250)}
    assert not drawn <= empty
    assert len(drawn - empty) > 5


def test_the_readout_says_gap_over_a_gap(make_view):
    v, rg = _axis_view(make_view, _with_a_gap())
    t = v.transform
    r = v.image_rect()
    px = int(t.x_of_walk(10.45))
    send_hover(v, QPoint(r.left() + px, r.top() + 20))
    m = float(v.metres_at_trace_units(t.trace_of_x(px)))
    assert v.readout_text() == f"{m:.2f} m along (gap)"
    send_hover(v, QPoint(r.left() + int(t.x_of_trace(50.5)), r.top() + 20))
    assert "(trace 50)" in v.readout_text()


def test_gap_readout_is_plain(make_view):
    """A lone trace in a gap is drawn, so the gap's read-out names nothing left out."""
    v, rg = _axis_view(make_view, _with_a_lift())
    t = v.transform
    r = v.image_rect()
    px = int(t.x_of_walk(11.0))  # between traces 99 and 100
    send_hover(v, QPoint(r.left() + px, r.top() + 20))
    m = float(v.metres_at_trace_units(t.trace_of_x(px)))
    assert v.readout_text() == f"{m:.2f} m along (gap)"


def test_a_click_in_a_gap_picks_nothing(make_view):
    v, rg = _axis_view(make_view, _with_a_gap())
    picks = []
    v.pick_requested.connect(lambda i, ns: picks.append(i))
    v.set_pick_mode(True)
    t = v.transform
    r = v.image_rect()
    y = r.top() + 30
    QTest.mouseClick(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + int(t.x_of_walk(10.45)), y),
    )
    assert picks == []
    # the positive control: a drawn trace takes the same click
    QTest.mouseClick(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + int(t.x_of_trace(50.5)), y),
    )
    assert picks == [50]


def test_a_pick_on_a_lone_trace_in_a_gap_is_drawn(make_view):
    v, rg = _axis_view(make_view, _with_a_lift())
    t = v.transform
    assert float(t.axis.drawn()[1][100] - t.axis.drawn()[0][100]) > 0.0  # drawn, not left out
    v.set_picks([(100, 50.0)])
    ((x, y),) = v._pick_positions(t)
    assert x == pytest.approx(t.x_of_walk(12.0))  # its walked metre
    assert y == pytest.approx(t.y_of_time(50.0))
    # a velocity point there is still found by a right click, as any other
    v.set_velocity_fit_mode(True)
    v.set_velocity_fit([(100, 50.0)], [])
    discarded = []
    v.velocity_point_discarded.connect(discarded.append)
    r = v.image_rect()
    ex, ey = v._velocity_positions(t)[0]
    _click(v, Qt.MouseButton.RightButton, QPoint(int(r.left() + ex), int(r.top() + ey)))
    assert discarded == [0]


def test_painting_a_gps_profile_interpolates_a_handful_of_times(make_view, monkeypatch):
    """I1: picks, working dots and saved fits map in one array pass each, and
    the walk window is not recomputed per point."""
    from nsgeo_qgis.ui import trace_axis as ta
    from nsgeo_qgis.ui.trace_axis import TraceAxis

    v = make_view()
    v.resize(VIEW_W, 264 + MARGIN_TOP + 28)
    v.show()
    rg = _rg()
    d = np.cumsum(np.full(rg.n_traces, 0.02))
    v.set_axes(rg.n_traces, rg.n_samples, rg.t0_ns, rg.dt_ns, d, axis=TraceAxis.from_distance(d))
    v.set_image(RadargramImage(rg).image)
    ns = rg.t0_ns + 10 * rg.dt_ns
    pts = [(i, ns) for i in range(30)]
    curve = [(i * 2.0, ns) for i in range(100)]
    v.set_picks(pts)
    v.set_velocity_fit(pts, curve)
    v.set_saved_velocity_fits([curve, curve, curve])
    real = ta.metres_at
    calls = []

    def spy(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(ta, "metres_at", spy)
    v.grab_image()
    assert len(calls) <= 15  # one per array pass, never one per point


# ---- no squeezed band: the profile marks nothing for a stretch the GPS barely moved over ----


def test_profile_has_no_squeezed_band(make_view):
    """200 traces at 2 cm; traces 80-100 only 1 mm apart. The top edge stays unpainted
    and the read-out over the stretch is the plain trace read-out."""
    steps = [0.02] * 80 + [0.001] * 20 + [0.02] * 99
    d = np.concatenate([[0.0], np.cumsum(steps)])
    rg = Radargram(data=np.random.default_rng(0).normal(size=(16, d.size)), dt_ns=0.5, t0_ns=0.0)
    v = make_view()
    v.resize(VIEW_W, 300)
    v.show()
    v.set_axes(d.size, 16, 0.0, 0.5, distance_along=d, axis=TraceAxis.from_distance(d))
    v.set_image(RadargramImage(rg).image)
    shot = v.grab_image()
    r = v.image_rect()
    for x in range(r.left(), r.right()):
        c = QColor(shot.pixel(x, r.top() + 2))
        assert not (
            abs(c.red() - 210) < 12 and abs(c.green() - 20) < 12 and abs(c.blue() - 50) < 12
        )
    t = v.transform
    send_hover(v, QPoint(r.left() + int(t.x_of_trace(90.5)), r.top() + 2))
    assert "squeezed" not in v.readout_text() and v.readout_text()


# ---- deleting a pick from the profile (#36) ---------------------------------

SHIFT = Qt.KeyboardModifier.ShiftModifier


def _right_click(v, x, y, mods=Qt.KeyboardModifier.NoModifier):
    r = v.image_rect()
    QTest.mouseClick(
        v, Qt.MouseButton.RightButton, mods, QPoint(round(r.left() + x), round(r.top() + y))
    )


def _hover_with(v, x, y, mods=Qt.KeyboardModifier.NoModifier):
    from qgis.PyQt.QtGui import QMouseEvent

    r = v.image_rect()
    local = QPointF(r.left() + x, r.top() + y)
    ev = QMouseEvent(
        QEvent.Type.MouseMove,
        local,
        QPointF(v.mapToGlobal(local.toPoint())),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        mods,
    )
    QApplication.sendEvent(v, ev)


def _deletes(v):
    got = []
    v.pick_delete_requested.connect(got.append)
    return got


def test_a_right_click_in_pick_mode_deletes_the_nearest_pick(view):
    v, _ = view
    v.set_picks([(100, 10.0), (101, 10.0)])
    (x1, _), (x2, y2) = v._pick_positions(v.transform)
    assert 0 < x2 - x1 < 10  # both within reach of one click
    got = _deletes(v)
    v.set_pick_mode(True)
    _right_click(v, x2 - 1, y2)  # nearer the second, yet the first is in reach too
    assert got == [1]


def test_a_right_click_deletes_only_within_ten_pixels(view):
    v, _ = view
    v.set_picks([(100, 10.0)])
    ((x, y),) = v._pick_positions(v.transform)
    got = _deletes(v)
    v.set_pick_mode(True)
    # Literal distances, as for the velocity discard: a 100 px reach must fail here.
    _right_click(v, x + 12, y)
    assert got == []
    _right_click(v, x + 8, y)
    assert got == [0]


def test_a_right_click_off_any_pick_deletes_nothing(view):
    v, _ = view
    v.set_picks([(100, 10.0)])
    got = _deletes(v)
    v.set_pick_mode(True)
    _right_click(v, 600, 200)
    assert got == []


def test_a_plain_right_click_with_pick_off_deletes_nothing_and_shift_does(view):
    v, _ = view
    v.set_picks([(100, 10.0)])
    ((x, y),) = v._pick_positions(v.transform)
    got = _deletes(v)
    _right_click(v, x, y)
    assert got == []
    _right_click(v, x, y, SHIFT)
    assert got == [0]


def test_shift_right_click_in_velocity_mode_deletes_a_pick_not_a_fit_point(view):
    v, _ = view
    v.set_picks([(100, 10.0)])
    v.set_velocity_fit_mode(True)
    v.set_velocity_fit([(100, 10.0)], [])
    ((x, y),) = v._pick_positions(v.transform)
    got = _deletes(v)
    discarded = []
    v.velocity_point_discarded.connect(discarded.append)
    _right_click(v, x, y, SHIFT)
    assert got == [0] and discarded == []
    _right_click(v, x, y)
    assert got == [0] and discarded == [0]


def test_shift_right_click_off_a_pick_in_velocity_mode_discards_no_fit_point(view):
    v, _ = view
    v.set_velocity_fit_mode(True)
    v.set_velocity_fit([(100, 10.0)], [])
    ((x, y),) = v._velocity_positions(v.transform)
    discarded = []
    v.velocity_point_discarded.connect(discarded.append)
    _right_click(v, x, y, SHIFT)
    assert discarded == []


def test_a_right_click_during_a_drag_select_leaves_the_drag_alone(view):
    v, _ = view
    v.set_picks([(150, 10.0)])
    ((px, py),) = v._pick_positions(v.transform)
    sel, cleared = [], []
    v.range_selected.connect(lambda a, b: sel.append((a, b)))
    v.selection_cleared.connect(lambda: cleared.append(1))
    got = _deletes(v)
    r = v.image_rect()
    _press_left(v, r.left() + 100, r.top() + 50)
    _send_move_while_pressed(v, QPoint(r.left() + 300, r.top() + 50))
    span = v._selection
    _right_click(v, px, py, SHIFT)
    assert got == [0]
    assert sel == [] and cleared == []  # the right click neither commits nor clears
    _release_left(v, r.left() + 300, r.top() + 50)
    assert sel == [span] and cleared == []


def test_the_marker_under_the_pointer_is_outlined_only_while_delete_is_armed(view):
    v, _ = view
    v.set_picks([(100, 10.0)])
    ((x, y),) = v._pick_positions(v.transform)
    _hover_with(v, x, y)
    assert v.hovered_pick() is None  # Pick off, no Shift: a right click would not delete
    _hover_with(v, x, y, SHIFT)
    assert v.hovered_pick() == 0
    v.set_pick_mode(True)
    _hover_with(v, x + 1, y)
    assert v.hovered_pick() == 0
    _hover_with(v, x + 30, y)
    assert v.hovered_pick() is None
    _hover_with(v, x, y)
    v.set_picks([(100, 10.0)])
    assert v.hovered_pick() is None


def test_the_outlined_marker_is_drawn_in_the_cursor_colour(view):
    v, _ = view
    v.set_picks([(100, 10.0)])
    v.set_pick_mode(True)
    ((x, y),) = v._pick_positions(v.transform)
    r = v.image_rect()

    def cursor_coloured_near_marker():
        img = v.grab().toImage()
        return any(
            QColor(img.pixel(round(r.left() + x) + dx, round(r.top() + y) - 9 + dy)).name()
            == CURSOR_COLOUR.name()
            for dx in range(-7, 8)
            for dy in range(-2, 3)
        )

    assert not cursor_coloured_near_marker()
    _hover_with(v, x, y)
    assert cursor_coloured_near_marker()


def test_ctrl_z_on_the_view_asks_for_undo(view):
    v, _ = view
    got = []
    v.undo_key_pressed.connect(lambda: got.append(1))
    QTest.keyClick(v, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert got == [1]
    QTest.keyClick(v, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert got == [1]


def test_ctrl_z_wins_over_an_application_undo_shortcut(view):
    from qgis.PyQt.QtGui import QKeySequence
    from qgis.PyQt.QtWidgets import QAction

    v, _ = view
    app_undo = []
    action = QAction(v.window())
    action.setShortcut(QKeySequence(QKeySequence.StandardKey.Undo))
    action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    action.triggered.connect(lambda: app_undo.append(1))
    v.window().addAction(action)
    got = []
    v.undo_key_pressed.connect(lambda: got.append(1))
    v.setFocus()
    QTest.keyClick(v, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert got == [1] and app_undo == []


def test_ctrl_z_with_a_child_of_the_view_focused_is_not_a_pick_undo(view):
    """The trim strip is the view's child, and its buttons take focus: Ctrl+Z there must
    not reach the view's pick undo, nor be kept from the application's own Undo."""
    from qgis.PyQt.QtGui import QKeySequence
    from qgis.PyQt.QtWidgets import QAction, QPushButton

    v, _ = view
    button = QPushButton("Undo", v)
    button.show()
    app_undo = []
    action = QAction(v.window())
    action.setShortcut(QKeySequence(QKeySequence.StandardKey.Undo))
    action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    action.triggered.connect(lambda: app_undo.append(1))
    v.window().addAction(action)
    got = []
    v.undo_key_pressed.connect(lambda: got.append(1))
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert got == []


def test_a_pick_drawn_outside_the_image_cannot_be_deleted(view):
    v, _ = view
    # A pick at the very top of the record: its tip sits on the image's top edge,
    # and one just above the shown window is clipped away entirely.
    v.set_picks([(100, v.transform.time_of_y(-5))])
    ((x, y),) = v._pick_positions(v.transform)
    assert y < 0
    assert v.pick_at(x, 0) is None


def test_a_pick_hidden_by_the_spectrum_cannot_be_deleted(view):
    """The spectrum draws no picks (#34), so a right-click there deletes none (#36)."""
    v, _ = view
    v.set_picks([(100, 10.0)])
    ((x, y),) = v._pick_positions(v.transform)
    got = _deletes(v)
    v.set_spectrum(np.zeros((8, 8)))
    _hover_with(v, x, y, SHIFT)
    assert v.hovered_pick() is None
    _right_click(v, x, y, SHIFT)
    assert got == []
    v.set_spectrum(None)
    _right_click(v, x, y, SHIFT)
    assert got == [0]


def test_a_densely_sampled_lit_fit_curve_stays_dashed(view):
    """#278: fit curves now crowd their samples at the bend, so a segment
    can be under a pixel long. Drawn one `drawLine` per segment, every segment
    restarted the dash pattern on a dash, and the selected fit's dashed blue
    curve came out solid. One polyline keeps the dashes running along it."""
    v, _rg = view
    t = v.transform
    ns = (t.time_lo + t.time_hi) / 2
    curve = [(float(i) / 4, ns) for i in range(int(t.trace_hi) * 4)]  # a quarter trace apart
    v.set_saved_velocity_fits([curve], highlighted=0)
    v.grab_image()  # warm-up: the first paint after a change is not the settled one
    shot = v.grab_image()
    r = v.image_rect()
    y = r.top() + round(t.y_of_time(ns))
    xs = range(r.left() + 20, r.right() - 20)

    def blue(x: int) -> bool:
        # the opaque selection blue, far bluer than red, which no grey
        # radargram pixel gets near (see the selection band test)
        return any(
            QColor(shot.pixel(x, yy)).blue() - QColor(shot.pixel(x, yy)).red() > 100
            for yy in (y - 1, y, y + 1)
        )

    inked = [blue(x) for x in xs]
    assert sum(inked) > len(inked) / 3  # the curve is drawn there
    gaps = sum(1 for a, b in zip(inked, inked[1:]) if a and not b)
    assert gaps >= 10  # and dashed: many dash-to-gap steps, not one solid line


# ---- navigate only (#185): while a velocity dialog is open, the view pans and
# zooms and takes no other gesture -----------------------------------------------
_GESTURE_SIGNALS = (
    "pick_requested",
    "velocity_point_requested",
    "velocity_point_discarded",
    "velocity_box_drawn",
    "velocity_mode_requested",
    "range_selected",
    "selection_cleared",
    "cutoff_dragged",
    "axis_menu_requested",
    "trim_dragged",
    "trim_edge_moved",
    "trim_row_clicked",
    "pick_delete_requested",
    "undo_key_pressed",
)


def _gestures(v):
    got: list[str] = []
    for name in _GESTURE_SIGNALS:
        getattr(v, name).connect(lambda *_, n=name: got.append(n))
    return got


def _every_gesture(v):
    """A click with each modifier, in each mode, a drag, a right click, a click
    on an axis and a drag of the cutoff line."""
    r = v.image_rect()
    mid = QPoint(r.left() + r.width() // 2, r.top() + r.height() // 2)
    for mods in (Qt.KeyboardModifier.NoModifier, _SHIFT, _CTRL, _CTRL | _SHIFT):
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, mods, mid)
    for setter in (v.set_pick_mode, v.set_velocity_fit_mode, v.set_trim_mode):
        setter(True)
        _click(v, Qt.MouseButton.LeftButton, mid)
        _click(v, Qt.MouseButton.RightButton, mid)
        _drag_traces(v, 20, 80)
        setter(False)
    _drag_traces(v, 20, 80)
    _click(v, Qt.MouseButton.LeftButton, QPoint(r.left() - 10, mid.y()))  # the depth axis
    _, _, line_y = _on_line(v)
    _press_left(v, r.left() + 100, r.top() + line_y)
    _send_move_while_pressed(v, QPoint(r.left() + 100, r.top() + line_y + 40))
    _release_left(v, r.left() + 100, r.top() + line_y + 40)
    # A right-click on a pick, in Pick mode and with Shift, and the Undo key (#36).
    t = v.transform
    v.set_picks([(50, 20.0)])
    on_pick = QPoint(round(r.left() + t.x_of_trace(50.5)), round(r.top() + t.y_of_time(20.0)))
    QTest.mouseClick(v, Qt.MouseButton.RightButton, _SHIFT, on_pick)
    v.set_pick_mode(True)
    _click(v, Qt.MouseButton.RightButton, on_pick)
    v.set_pick_mode(False)
    v.setFocus()
    QTest.keyClick(v, Qt.Key.Key_Z, _CTRL)


def test_every_gesture_reaches_the_view_when_not_navigating_only(view):
    # The control for the test below: these gestures are real ones.
    v, _ = view
    got = _gestures(v)

    _every_gesture(v)

    assert {
        "pick_requested",
        "velocity_mode_requested",
        "velocity_point_requested",
        "range_selected",
        "trim_dragged",
        "axis_menu_requested",
        "cutoff_dragged",
        "pick_delete_requested",
        "undo_key_pressed",
    } <= set(got)


def test_navigate_only_takes_no_pick_trace_trim_or_selection(view):
    v, _ = view
    got = _gestures(v)
    v.set_navigate_only(True)

    _every_gesture(v)

    assert got == []
    assert v._selection == (-1, -1)


def test_navigate_only_still_zooms_and_pans(view):
    v, _ = view
    r = v.image_rect()
    v.set_navigate_only(True)
    ev = QWheelEvent(
        QPointF(404, 154),
        QPointF(404, 154),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(v, ev)
    assert (v.transform.trace_lo, v.transform.trace_hi) == pytest.approx(_ZOOMED_TRACES)
    zoomed = v.transform
    QTest.mousePress(
        v,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 200, r.top() + 100),
    )
    _send_move_while_pressed(
        v, QPoint(r.left() + 250, r.top() + 120), held_button=Qt.MouseButton.MiddleButton
    )
    QTest.mouseRelease(
        v,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 250, r.top() + 120),
    )
    assert v.transform.trace_lo < zoomed.trace_lo
    assert v.transform.time_lo < zoomed.time_lo


def test_navigate_only_drops_a_gesture_already_under_way(view):
    v, _ = view
    got = _gestures(v)
    _drag_traces(v, 20, 80, release=False)
    v.set_navigate_only(True)
    r = v.image_rect()
    _release_left(v, r.left() + 300, r.top() + 30)
    assert got == []


def test_navigate_only_off_gives_the_gestures_back(view):
    v, _ = view
    got = _gestures(v)
    v.set_navigate_only(True)
    v.set_navigate_only(False)
    v.set_pick_mode(True)
    r = v.image_rect()
    _click(v, Qt.MouseButton.LeftButton, QPoint(r.left() + 100, r.top() + 50))
    assert got == ["pick_requested"]


def test_navigate_only_disables_the_bottom_overlay_and_gives_it_back(view):
    # The trim strip floats over the view as its child: its Trim, Keep and
    # Undo buttons are trimming, which waits too.
    from qgis.PyQt.QtWidgets import QPushButton

    v, _ = view
    strip = QPushButton("Trim")
    v.set_bottom_overlay(strip)

    v.set_navigate_only(True)
    assert not strip.isEnabled()
    v.set_navigate_only(False)
    assert strip.isEnabled()


def test_navigate_only_shows_the_plain_arrow(view):
    v, _ = view
    r = v.image_rect()
    v.set_pick_mode(True)
    v.set_navigate_only(True)

    send_hover(v, QPoint(r.left() + 100, r.top() + 50))

    assert v.cursor().shape() == Qt.CursorShape.ArrowCursor
