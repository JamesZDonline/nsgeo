"""The profile dock: the profile viewer plus display-gain controls, bound
to the session. Opens the current line with header-derived axes before
samples arrive, renders once they do, and re-renders whenever the stack
changes -- with the axes following whatever the stack currently produces
(a time-zero crop shortens the sample axis, for instance).

Display gain (percentile clip, colormap) lives here, not in a processing
dock, because it changes only the colour mapping and is never recorded in
a stack.

Owns the `ProfileView` it displays (`self.view = ProfileView(body)`, and
`body` is this dock's own central widget): Qt's parent/child ownership is
what controls destruction order in production, the same way SurveyDock
owns its tree. A test that builds a `ProfileDock` directly still owns a
top-level widget with no parent of its own, so it must tear it down itself
(`hide()` then `deleteLater()`) rather than let Python's GC race Qt's own
teardown -- see `test_plugin_profile_view.py`'s `make_view` fixture for
the same hazard and pattern this file's own tests copy.

The display limit: the percentile of the radargram the image is *measured
on*, which is not always the one shown. With a gain curve in the stack the
limit is taken from the stack with every enabled curve step switched off
(`_scale_reference`), so dragging a curve brightens or darkens a band
against a scale that holds still, instead of the scale chasing the curve
(spec §3, call 1). A difference view is its own scale (call 4). The time
cutoff is never bypassed in that measurement, so selecting the cutoff row
shows more record without changing the brightness (call 11). A row handle's
fallback input view (Time zero, below) is its own scale too: the record drawn
is the record measured.

The handle: a step with a `time`- or `row`-kind parameter that is visible in
the step's current mode (`handle_spec`) is drawn as a draggable line. The
*handle row* is the selected row, but only when no preview is up, a working
line is open and the step now at that row has such a parameter. It is
resolved against the live stack at every render and every drag, never cached:
a line switch or a stack edit can change what sits at the selected row, and a
remembered "this is the handle" would then bypass, or write onto, the wrong
step.

What the image shows while a handle row is selected depends on its kind. A
`time` handle (the cutoff) shows the stack with that step bypassed, so there
is something below the line to drag it over. A `row` handle (Time zero's first
kept row) shows the same bypass, relabelled onto the line's clock
(`relabel_onto`), so the processed look holds (spec §4.14 Q3), and leaves
out the time cutoffs after Time zero too, so it runs to the record's full
depth (§4.14 Q5); a cutoff before it stays, as part of what it receives. It
falls back to what the step receives -- the step before it, or the source -- in two
cases: a later step refuses the uncropped record (migration), or the bypass's
first row is at another radar-clock time or dt than the input's (a later Time
zero), where the line's row would mean something else. A shorter bypass is
still drawn if one arises, but a cutoff no longer causes it.

The window across lines: every line on a grid, along the same axis, is drawn
against one ruler (`_ruler_for`), and `_set_axes_holding` carries the window
over in metres along the grid. A GPS line running along a grid axis is on that
ruler too, drawn at the metres its traces fall at on it (`_ruled`, M17c Plan B).
On leaving a ruled view (or clearing it) it files the window under that ruler's
key (`_held`), and the next line on that ruler starts from it, so a glance at a
cross-line (another ruler) does not lose the hold. An axis the view shows whole
-- the whole ruler, or the whole record -- is filed as "whole" rather than as
numbers: the next line starts at its own fit there, so Fit stays Fit across a
grid resize, and a record that grows (a bypassed step, a longer line) is shown
in full instead of cropped to the window the shorter one had. A genuine zoom is
held in metres (and ns), down to `with_window`'s minimum span, with the time
window clamped into each line's own record. The hold covers opening a line and
the hover preview alike, and runs on the header-only axes too, so the load that
follows does not move it. A re-render of the same line keeps the exact
transform object (not an equal one), so a stack or display change leaves the
zoom alone. The held windows are forgotten when the site closes.

Trim traces (#241, spec §4.2): a checkable button after 1:1, enabled while a
line (not a cut) is the working line. While it is on, the trim strip floats over the
bottom of the profile (it never resizes the view), the line's suggestions, trims and
kept rows are outlined on the profile (never a preview's: a preview is not a write
target), and a GPS line on True distance is drawn by the wheel with its carries kept as
gaps (D5, changed at the walkthrough: F3). Only the drawing changes: the line's
source, and so its processing, keeps its Spacing. Trim traces, Pick and Velocity
are exclusive; `trim_mode_changed` tells the plugin. The suggestion service is
made when first asked for and closed with the site.

Spectrum (#34): turned on from the Processing panel's View menu, beside Difference, through
`set_spectrum_mode`. While it is active (on, and a line rather than a cut on show) the picture
is the spectrum of whatever the time view would show (`current_radargram`), drawn by
`spectrum_rows` as a radargram whose rows are frequency bins, in dB against the strongest on
the line, so the transform, zoom, ruler, trims and cursor work unchanged. The display gain and
colour table give way to a dB range and the single-sided tables; the view hides every overlay
that is a time and draws each enabled Bandpass step's Low and High; the gain strip hides and
its latest request comes back afterwards. Windows held across lines are filed per mode
(`_held_spectrum`), a toggle keeps the traces in view, and a spectrum first shown opens down to
its 60 dB extent (`open_extent_mhz`). On a cut it waits, still on. `spectrum_mode_changed`
tells the plugin, which greys Pick and Velocity. The axis menu's "Back to time view" turns it
off here and asks the plugin, by `spectrum_off_requested`, to clear the View menu's item.

Signal/slot hazard: an exception raised inside a slot connected via
`connect()` never reaches whatever emitted the signal -- PyQt prints the
traceback to stderr and `emit()` returns as if the slot had succeeded (see
`nsgeo_qgis.plugin`'s module docstring, and `nsgeo_qgis.ui.survey_dock`/
`nsgeo_qgis.ui.profile_view` for the same `_log`-and-guard pattern this
file copies -- `nsgeo_qgis.log` is the one shared `log()` all three use,
not a fourth copy of the same two lines). Every slot below that does real
work guards its own body and reports through `_log` rather than let a
real failure -- a stale key, a placement whose `distance_along()` raises
for a time-triggered line (SurveyDock marks such a line "unplaced" in the
tree for the same reason; here it just means "no distance axis, fall back
to trace index" -- see `_safe_distance`) -- vanish silently.

`current_radargram()` is the one place a *processing* failure (a bad step,
e.g. a bandpass whose high cut exceeds Nyquist, or a difference view whose
step index no longer exists, or changes the sample count) is turned into
the `error` signal instead of an exception, so a bad step leaves the
previous render on screen with a message rather than blanking the view. A
difference view it cannot give is declined with a message, and the
ordinary view (the result, or a selected cutoff's bypass) is shown instead.
"""

from __future__ import annotations

import datetime as _dt
import math
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from nsgeo.geometry import Grid, MeasuringAxis, RuledLine, TrackPlacement, wheel_on_ruler
from nsgeo.hyperbola_trace import TraceBox, trace_hyperbola
from nsgeo.model import Trim, is_cut_key, move_trim
from nsgeo.processing import (
    ParamSpec,
    Radargram,
    StepStack,
    build_step,
    first_break_ns,
    param_visible,
    retime_ns,
)
from nsgeo.render import (
    DEFAULT_COLORMAP,
    colormap,
    colormap_names,
    row_envelope,
    section_rgba8,
)
from nsgeo.spectrum import open_extent_mhz, spectrum_size, to_db, trace_spectra
from nsgeo.velocity import VelocityModel, resolve_velocity
from nsgeo.velocity_display import (
    QUANTITIES,
    QUANTITY_RDP,
    QUANTITY_VELOCITY,
    velocity_fit_text,
    velocity_text,
)
from nsgeo.velocity_fit import (
    CROSSES_CARRY_FIT,
    HyperbolaFit,
    StoredFit,
    fit_at_zero,
    fit_crosses_carry,
    fit_hyperbola,
    fit_lead_ns,
    hyperbola_sample_x,
    hyperbola_time,
    poorly_constrained,
    radar_clock_note,
)
from nsgeo.velocity_source import VelocitySource
from nsgeo.wavelength import (
    centre_frequency_mhz,
    enabled_bandpasses,
    measured_record,
    wavelength_m,
    wavelength_text,
    wavelength_tip,
)
from qgis.core import Qgis, QgsSettings
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.cut_sections import MODE_LINES, MODE_SLICE, MODES, CutSection, CutSections
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.qtcompat import event_pos
from nsgeo_qgis.render.qimage import RadargramImage, SpectrumImage, rgba_to_qimage
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slices_plan import METHOD_LABELS
from nsgeo_qgis.suggestions import SuggestionService
from nsgeo_qgis.surface_plan import time_base_of_provenance
from nsgeo_qgis.ui.gain_strip import GainStrip, Headroom
from nsgeo_qgis.ui.profile_view import AXIS_UNITS, MARGIN_TOP, ProfileView, TrimRow
from nsgeo_qgis.ui.ruler import (
    Ruler,
    metres_at,
    metres_to_trace,
    ruler_for,
    trace_to_metres,
    trace_units_at,
)
from nsgeo_qgis.ui.trace_axis import TraceAxis, wheel_with_carries
from nsgeo_qgis.ui.trim_strip import CARRY_REASON, CARRY_STATES, StripRow, TrimStrip, count_text
from nsgeo_qgis.ui.velocity_fits import line_fit_model
from nsgeo_qgis.ui.view_transform import ViewTransform, carry_time_window
from nsgeo_qgis.velocity_records import applied_now, fit_record, line_label

SLICE_BAND_KEY = "nsgeo/profile/sliceBand"
#: Where every cut's section comes from, "lines" or "slice" (#215); remembered like the band.
CUT_MODE_KEY = "nsgeo/profile/cutMode"
CUT_MODE_LABELS = {MODE_LINES: "Lines", MODE_SLICE: "Slice"}
CUT_MODE_TIP = (
    "Section from. Lines: each line the cut crosses gives a column, signed, with the slice "
    "preset's steps but not AGC or an amplitude transform, and one gain shared by the "
    "grid's lines. Slice: what the slice shows, read from the Map panel's cube."
)
LINES_METHOD_TEXT = "lines, {n} crossed"
LEFT_AXIS_KEY = "nsgeo/profile/leftAxis"
RIGHT_AXIS_KEY = "nsgeo/profile/rightAxis"
# Velocity or RDP in every velocity readout of the panel (#289), remembered as
# the axis units are: in QGIS settings, for every site.
VELOCITY_QUANTITY_KEY = "nsgeo/profile/velocityQuantity"
VELOCITY_CHOICE_TIP = "Click to show velocity or relative permittivity (RDP)"
VELOCITY_QUANTITY_TEXTS = (
    ("Velocity (m/ns)", QUANTITY_VELOCITY),
    ("Relative permittivity (RDP)", QUANTITY_RDP),
)
AXIS_DEPTH_GREYED_TIP = "Depth needs a velocity for this line"
TRUE_SCALE_TIP = (
    "True scale: a metre down is as long as a metre along the line, at the line's velocity"
)
TRUE_SCALE_GREYED_TIP = "True scale needs metres along the line and a velocity"
TRUE_SCALE_FLAT_TIP = (
    "True scale needs some distance along the line in view: this stretch was recorded "
    "standing still"
)
SLICE_BAND_TIP = (
    "Show or hide the slice's depth window on the profile. The window is kept while it's hidden."
)
SLICE_BAND_GREYED_TIP = (
    "No slice depth window yet: the band appears once the Map panel shows a slice."
)


TRIM_TIP = (
    "Trim traces: suggestions of spin filler on this line, outlined to trim or keep. "
    "Drag across the profile to trim traces of your own."
)
SPECTRUM_AXIS_TIP = "The unit menu comes back in the time view."
BACK_TO_TIME_TEXT = "Back to time view"
SPECTRUM_RANGE_TIP = (
    "How far below the strongest frequency on the line the colours reach. Weaker "
    "frequencies are drawn at the bottom colour."
)
#: The Spectrum view's range slider, in dB (#34), and its starting value and table.
SPECTRUM_RANGE_DB = (20, 100)
SPECTRUM_DEFAULT_DB = 60
SPECTRUM_DEFAULT_COLORMAP = "amp_heat"


def spectrum_rows(rg: Radargram) -> Radargram:
    """`rg`'s per-trace spectra in dB as a radargram whose rows are frequency bins: `dt_ns`
    holds the bin width in MHz and `t0_ns` is minus half of it, so row k is centred on
    k bins and the view's transform, zoom, ruler and trims work unchanged. The trace
    fields (`dx_m`, `trace_x_m`, `trace_index`, `gap_after`) are carried over, so a
    compacted record expands with its trimmed columns blank, as the time view does."""
    _, df = spectrum_size(rg.n_samples, rg.dt_ns)
    return Radargram(
        data=to_db(trace_spectra(rg.data, rg.dt_ns)),
        dt_ns=df,
        t0_ns=-df / 2,
        dx_m=rg.dx_m,
        trace_x_m=rg.trace_x_m,
        trace_index=rg.trace_index,
        gap_after=rg.gap_after,
    )


def band_lines(stack: StepStack) -> list[tuple[float, str]]:
    """Low and High of each enabled Bandpass step, in stack order, as (MHz, label)."""
    out: list[tuple[float, str]] = []
    for step, enabled in stack.entries:
        if enabled and getattr(step, "name", None) == "bandpass":
            low, high = float(step.params["low_mhz"]), float(step.params["high_mhz"])
            out += [(low, f"Low {low:g} MHz"), (high, f"High {high:g} MHz")]
    return out


@dataclass(frozen=True)
class _TrimEntry:
    """A strip row and where it came from: its index in the line's trims or kept rows, or,
    for a suggestion, the suggestion's own (first, last) before any edge was dragged."""

    row: StripRow
    index: int = -1
    origin: tuple[int, int] | None = None


def profile_settings() -> Any:
    """The one door to the Profile panel's remembered choices (tests swap it)."""
    return QgsSettings()


def remembered_cut_mode() -> str:
    """The remembered *Section from* choice; anything not one of `MODES` means Lines."""
    value = str(profile_settings().value(CUT_MODE_KEY, MODE_LINES))
    return value if value in MODES else MODE_LINES


ALL_TRIMMED_TEXT = "Every trace on this line is trimmed"
STEPS_REFUSED_TEXT = "This line's steps can't run. See the Processing panel."
PREVIEW_STEPS_REFUSED_TEXT = (
    "{name}'s steps can't run. Select it to see why in the Processing panel."
)
PALETTE_ON_CUT_TIP = "A cut uses the Map panel's palette."
KRIGING_PREVIEW_ON_PREVIEW = "Kriging preview (minimum curvature when opened)"
KRIGING_PREVIEW_SOLVING = "Kriging preview · minimum curvature {done} of {total} depths"
KRIGING_PREVIEW_STOPPED = (
    "Kriging preview · minimum curvature stopped at {done} of {total} depths"
    " (open the cut again to retry)"
)
SITE_VIEW_SUFFIX = " · site view, not normalised"
OTHER_CLOCK_SUFFIX = " · {n} picks on another clock"
NO_DISTANCE_CALIBRATION = (
    "This line has no distance calibration (no traces per metre, as with time-triggered "
    "collection), so a hyperbola cannot be fitted."
)
# A carry is a break in the measuring axis: the cart was lifted, and the distance
# across it is not the distance the radar travelled (#262).
CROSSES_CARRY_POINTS = (
    "These points cross a carry, where the cart was lifted; a fit stays on one side of it."
)
CROSSES_CARRY_BOX = "This box crosses a carry, where the cart was lifted; draw it on one side."
MEASURED_BY_GPS = "Measured by the GPS: this line has no traces per metre."


def handle_spec(step: Any) -> ParamSpec | None:
    """The spec of a step's draggable parameter: the first of kind `time` or
    `row` that is visible for the step's own params (spec §4.11). None when it
    has none, as Time zero has none in `first_break` mode. Decided by the
    schema's kind, never by the step's name, as `gain_curve_link.py`'s
    `_curve_param_name` does for the gain curve."""
    params = step.params
    for spec in type(step).schema():
        if spec.kind in ("time", "row") and param_visible(spec, params):
            return spec
    return None


def _same_axis(a: TraceAxis | None, b: TraceAxis | None) -> bool:
    """True when two trace axes lay a line out the same way (both None counts)."""
    if a is None or b is None:
        return a is b
    return np.array_equal(a.distance, b.distance) and np.array_equal(a.drawn()[0], b.drawn()[0])


def _shows_whole_line(t: ViewTransform) -> bool:
    """The window spans the whole of the line's extent (Fit, along the line)."""
    blo, bhi = t.trace_bounds
    return abs(t.trace_lo - blo) <= 0.5 and abs(t.trace_hi - bhi) <= 0.5


def relabel_onto(rg: Radargram, zero_ns: float) -> Radargram:
    """`rg` on the clock whose zero is `zero_ns`: the same data and rows, with
    `t0_ns` and `zero_ns` moved so every sample keeps its radar-clock time
    (spec §4.11). A no-op when the zero is already that."""
    return rg.replace(t0_ns=rg.t0_ns + (rg.zero_ns - zero_ns), zero_ns=zero_ns)


def curve_param_name(step: Any) -> str | None:
    """The name of a step's curve-kind parameter, if it has one. Decided by
    the schema's kind, never by the step's name; the same shape as
    `handle_spec`."""
    for spec in type(step).schema():
        if spec.kind == "curve":
            return str(spec.name)
    return None


def _fit_t0_at_line_zero(session: SiteSession, key: str, line: Any, fit: StoredFit) -> float | None:
    """`fit`'s t0 measured from the line's current time zero with its measuring
    axis and its antenna separation (#296); None when its points lie either
    side of a carry (found with or without a zero); the stored t0 when that
    zero is unknown or the fit cannot be measured for another reason."""
    zero = session.line_zero(key)
    try:
        axis = line.measuring_axis()
        if zero is None:
            crosses = fit_crosses_carry(fit, axis.carries, line.trimmed_traces())
            return None if crosses else fit.t0_ns
        antsep, lead = line_fit_model(session, key)
        return fit_at_zero(
            fit,
            axis.metres,
            zero,
            line.trimmed_traces(),
            axis.carries,
            antsep_m=antsep,
            lead_ns=lead,
        ).t0_ns
    except ValueError as exc:
        return None if str(exc) == CROSSES_CARRY_FIT else fit.t0_ns


def velocity_source(session: SiteSession, key: str) -> str:
    """Name whichever tier `nsgeo.velocity.resolve_velocity` actually used:
    "line override" (or "line override (fit at 18.4 ns)" when the override
    was measured from a stored fit, "line override, average of 3 fits" from
    several), "Grid <id>" (with ", average of 6 fits" or ", fit on FILE__003"
    when the grid remembers its fits), a header-dielectric fallback, or
    "unknown source" when none of those three account for the result.

    This mirrors `resolve_velocity`'s own precedence (line override, then
    the grid's model, then the header's dielectric) -- but does not
    *re-decide* it. Instead it checks the actual object `resolve_velocity`
    returned against each of the three candidates it is documented to
    return, by *value* (`==`, not `is`): a `VelocityModel` is a frozen
    dataclass with value equality, so this is correct whether or not
    `resolve_velocity` happens to return the original object or an
    equal copy of it -- unlike an identity (`is`) comparison, which a
    review confirmed is strictly weaker (a `resolve_velocity` that
    returns `VelocityModel(layers=grid.velocity.layers)` instead of
    `grid.velocity` itself would fool an identity check into falling
    through to the wrong tier, but cannot fool `==`).

    Reordering the three known tiers is still always named correctly,
    because every candidate is still checked. What this can *not* do is
    invent a name for a tier that does not exist yet: if GitHub issue #4
    adds a fourth tier (e.g. a site-level default) and a line resolves to
    it, none of the three `==` checks below matches, and this returns
    "unknown source" rather than guessing "header ε ..." -- a label that
    confidently names the wrong tier is worse than no label at all, so the
    fallback is an explicit check against the header candidate, not a
    blind `else`.
    """
    line = session.line_for_key(key)
    grid = session.grid_for_line(line)
    resolved = resolve_velocity(line, grid)
    if resolved == line.velocity:
        # A measured velocity stays distinguishable from a typed one (spec §6.1).
        record = line.velocity_source
        if record is not None and record.is_average:
            return f"line override, {record.summary()}"
        fit = line.velocity_fits.get(line.velocity_from_fit) if line.velocity_from_fit else None
        if fit is not None:
            t0 = _fit_t0_at_line_zero(session, key, line, fit)
            if t0 is None:
                return f"line override (its fit {CROSSES_CARRY_FIT})"
            return f"line override (fit at {t0:.1f} ns)"
        return "line override"
    if grid is not None and resolved == grid.velocity:
        return _grid_label(grid)
    if resolved == VelocityModel.from_dielectric(line.header.epsr):
        return f"header ε {line.header.epsr:g}"
    return "unknown source"


def grid_velocity_label(session: SiteSession, grid_id: str) -> str:
    """What the Slices panel says a grid's depths come from: "Grid G2" with
    ", average of 6 fits" or ", fit on FILE__003" when it remembers its fits,
    else the header dielectric of the grid's first line, named, the line
    `SiteSession.grid_depth_velocity` takes it from. `KeyError` as that does."""
    key = session.grid_depth_line(grid_id)
    if key is None:
        return _grid_label(session.grid(grid_id))
    line = session.line_for_key(key)
    return f"header ε {line.header.epsr:g}, {line_label(line)}"


def _grid_label(grid: Grid) -> str:
    """A grid's own velocity, named: "Grid G2", with ", average of 6 fits"
    or ", fit on FILE__003" when it remembers its fits."""
    if grid.velocity_source is not None:
        return f"Grid {grid.id}, {grid.velocity_source.summary()}"
    return f"Grid {grid.id}"


#: Letters of a palette's name the colormap combo keeps when the bar is squeezed:
#: `grey_bla…` and `grey_whi…` still tell the two greys apart.
COMBO_KEEPS = 8


class _ClickFilter(QObject):
    """Says where a label was pressed, with either button: the velocity label
    opens its menu the way a press on a y axis opens the unit menu. The press
    is passed on, not eaten."""

    clicked = pyqtSignal(QPoint)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 -- Qt override
        try:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() in (
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.RightButton,
            ):
                self.clicked.emit(watched.mapToGlobal(event_pos(event).toPoint()))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not read the click on the velocity: {exc}", Qgis.MessageLevel.Critical)
        return False


class _PaletteCombo(QComboBox):
    """The colormap combo. It asks for its longest name, but when the bar is squeezed
    to its minimum (900 px, the walkthrough's docked width) it gives way down to
    `COMBO_KEEPS` letters and an ellipsis, which Qt draws elided."""

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        try:
            fm = self.fontMetrics()
            names = [self.itemText(i) for i in range(self.count())]
            longest = max((fm.horizontalAdvance(n) for n in names), default=0)
            kept = max((fm.horizontalAdvance(n[:COMBO_KEEPS] + "\u2026") for n in names), default=0)
            return QSize(max(0, hint.width() - max(0, longest - kept)), hint.height())
        except Exception as exc:  # an override that raises is a hard crash
            _log(f"palette combo width: {exc!r}")
            return hint


#: The gain slider's width with room, and the least it gives way to in a squeezed bar.
SLIDER_PX, SLIDER_MIN_PX = 120, 64


class _GainSlider(QSlider):
    """The display gain slider: `SLIDER_PX` wide while the bar has room, down to
    `SLIDER_MIN_PX` when it is squeezed to its minimum."""

    def __init__(self) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, self.sizePolicy().verticalPolicy())
        self.setMaximumWidth(SLIDER_PX)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(SLIDER_PX, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(SLIDER_MIN_PX, super().minimumSizeHint().height())


class _FitButton(QToolButton):
    """The Fit split button. It asks for the width of its widest action label, so
    picking a fit never moves the buttons after it while the bar has room; squeezed
    to the bar's minimum it may shrink to its own label, never clipping it. The width
    is worked out again on a font or style change, which alter what each label needs."""

    def __init__(self) -> None:
        super().__init__()
        self._actions: tuple[Any, ...] = ()
        self._busy = False
        self._widest = 0
        # A tool button is Fixed across, which pins its minimum to its size hint.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, self.sizePolicy().verticalPolicy())

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        return QSize(max(hint.width(), self._widest), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return super().sizeHint()  # the label shown now, whole

    def set_actions(self, actions: tuple[Any, ...], default: Any) -> None:
        self._actions = actions
        self.setDefaultAction(default)
        self._hold_widest()

    def _hold_widest(self) -> None:
        if not self._actions or self._busy:
            return
        self._busy = True
        try:
            current = self.defaultAction()
            widest = 0
            for action in self._actions:
                self.setDefaultAction(action)
                widest = max(widest, super().sizeHint().width())
            self.setDefaultAction(current)
            self._widest = widest
            self.updateGeometry()
        finally:
            self._busy = False

    def event(self, e: Any) -> bool:
        handled = super().event(e)
        try:
            if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
                self._hold_widest()
        except Exception as exc:  # an override that raises is a hard crash
            _log(f"fit button width: {exc!r}")
        return handled


class ProfileDock(QgsDockWidget):
    error = pyqtSignal(str)
    pick_requested = pyqtSignal(str, int, float)
    # A pick to delete (#36): the displayed key and the pick's row id. qint64, not int:
    # a C++ int wraps a fid past 2**31 into another row's.
    pick_delete_requested = pyqtSignal(str, "qint64")
    pick_undo_requested = pyqtSignal()  # Ctrl+Z on the profile (#36)
    gain_points_changed = pyqtSignal(list)
    gain_reset_requested = pyqtSignal()
    difference_cleared = pyqtSignal()
    velocity_mode_requested = pyqtSignal()  # relayed from the view; wired in the plugin
    trim_mode_changed = pyqtSignal(bool)  # Trim traces on or off
    #: Spectrum is active (its button checked and a line, not a cut, on show) or not.
    spectrum_mode_changed = pyqtSignal(bool)
    spectrum_off_requested = pyqtSignal()  # the axis menu's "Back to time view"
    #: A line's suggestions are computed (the Survey badges and the map circles follow it).
    suggestions_ready = pyqtSignal(str)

    def __init__(self, session: SiteSession, parent: QWidget | None = None) -> None:
        super().__init__("nsgeo Profile", parent)
        self.setObjectName("nsgeoProfileDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.BottomDockWidgetArea | Qt.DockWidgetArea.TopDockWidgetArea
        )
        self.session = session
        self.image: RadargramImage | SpectrumImage | None = None
        self._difference_index = -1
        # The step object the Difference view is on (final review, #13): a
        # move re-indexes it, and the view follows the object, not the row.
        self._difference_step: Any = None
        # The hyperbola points clicked so far, in view units (trace, ns).
        # The dock owns this list; the view only paints it.
        self._velocity_points: list[tuple[int, float]] = []
        # (line key, fit id) of the fit Save fit just stored, while the working
        # points are empty after it (#128). Apply to line / grid act on that
        # fit; every reset of `_velocity_points` ends it too.
        self._just_saved: tuple[str, str] | None = None
        # Why the last box drew nothing. It shows in the velocity strip's note
        # and ends with the next edit (a dot added or removed, or another box),
        # Clear, Save fit, a line switch or velocity mode going off.
        self._box_note = ""
        self._velocity_fit: HyperbolaFit | None = None
        self._velocity_mode = False
        # The row id of each pick on the view, parallel to what `_refresh_picks` gave
        # `view.set_picks`, so a marker's index names its row (#36).
        self._pick_ids: list[int] = []
        # The working line's saved fits measured again (`fit_at_zero`, None for one
        # that cannot be), with what that measuring read: a repaint with the same
        # inputs reuses them instead of refitting every fit (#262).
        self._remeasured: tuple[Any, list[StoredFit | None]] | None = None
        # (line key, fit id) the velocity dialog has selected, drawn bold.
        self._highlighted_fit: tuple[str, str] | None = None
        # The fit a velocity dialog is reviewing (#185): its line's saved fits are
        # drawn even on a preview, and the view is framed on it once its picture
        # is drawn (`_frame_pending`). The working line and its view as the review
        # began, and the windows held per ruler then, put back when it ends.
        self._review: tuple[str, str] | None = None
        self._frame_pending = False
        self._review_snapshot: tuple[str | None, ViewTransform | None] | None = None
        self._review_held: dict[Any, Any] | None = None
        self._working_key: str | None = None
        self._shown_placement: Any = None  # the placement `_show_line` last drew
        self._axes_key: str | None = None  # the line the view's axes were last set for
        self._axes_zero = 0.0  # the zero_ns of the drawing those axes were set for
        # The true distance of the line those axes were set for, and whether they were set
        # while trimming (its wheel layout, F3). A window is filed in true metres, whichever
        # layout is showing, and a toggle keeps the line's own trace window.
        self._axes_distance: np.ndarray | None = None
        self._axes_trim = False
        # True when those axes are header-only (`_take_down_picture`): on the radar
        # clock, not one the user zoomed on, so the clock rule skips them.
        self._axes_from_header = False
        self._shown_radargram: Radargram | None = None  # what `_render` last drew
        # Whether a row handle's view drew the bypass (True) or the input (False).
        self._row_view_is_bypass = False
        self._slice_band: tuple[float, float] | None = None  # cube clock, as announced
        self._cube_zero_lookup: Callable[[str], float | None] | None = None
        # ruler key -> (lo_m, hi_m, time_lo, time_hi): the window last shown on
        # it. A None pair means the whole ruler (metres) or the whole record
        # (time) was showing, so the next line starts from its own fit there.
        self._held: dict[
            tuple[str, str],
            tuple[float | None, float | None, float | None, float | None],
        ] = {}
        self._preview_key: str | None = None
        self._strip_was_visible = False
        self._deferred_strip: tuple[list[list[float]], Any, float | None] | None = None
        # The Processing panel's selected row, and the step object the
        # cutoff line was last read from. Neither says which step is the
        # cutoff: see `_handle_row` and the module docstring.
        self._selected_row = -1
        self._cutoff_step: Any = None
        # A cut's section, from the Slices panel's cube (cut spec §4.3). While
        # one is shown `image` stays None: a section is drawn by `_draw_cut`.
        self._cut_sections: CutSections | None = None
        self._cut_shown: CutSection | None = None
        #: The shown cut's title without the picks count, and the picks left out
        #: for being on another clock (cut spec call 18). The title is built in
        #: `_apply_cut_title` alone.
        self._cut_title: str | None = None
        self._cut_other_clock = 0
        #: (cut key, distance) a Surfaces outlier click asked the cursor to go to, kept until that
        #: cut's section is shown, or another key is.
        self._cut_aim: tuple[str, float] | None = None
        # Trim traces (#241). The suggestion service is made when first asked for and closed
        # with the site. The entries are the strip's rows, in its order; the selected one is
        # remembered by its traces, so it survives a Trim, a Not filler or an Undo of itself.
        self._trim_mode = False
        self._suggestions: SuggestionService | None = None
        self._trim_entries: list[_TrimEntry] = []
        #: The strip row of each outline the view holds (a carry row has none).
        self._trim_drawn: list[int] = []
        self._trim_selected: tuple[int, int] | None = None
        # (line key, first, last) of a suggestion -> the edges dragged onto it. Session only.
        self._suggestion_edges: dict[tuple[str, int, int], tuple[int, int]] = {}
        self._trim_refreshing = False
        # Spectrum (#34). Windows held across lines are filed per mode: a frequency window
        # is never put on a time axis. `_axes_spectrum` is the mode the view's axes were
        # last set in, which files the departing window under the right one.
        self._held_spectrum: dict[
            tuple[str, str],
            tuple[float | None, float | None, float | None, float | None],
        ] = {}
        self._axes_spectrum = False
        self._spectrum_was_active = False
        self._spectrum_on = False  # asked for by the View menu; waits out a cut
        # The frequency window a spectrum opened on by itself (its 60 dB extent): not a
        # zoom, so it is filed as the whole record, and the next line opens on its own.
        self._open_window: tuple[float, float] | None = None
        #: Where the shown spectrum first opens down to (MHz), from its average.
        self._open_top: float | None = None
        #: The latest `show_gain_strip` request, replayed when Spectrum goes off.
        self._strip_request: tuple[Any, Any, float | None] | None = None

        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 2, 4, 4)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Display gain"))
        self.percentile_slider = _GainSlider()
        self.percentile_slider.setRange(500, 1000)
        self.percentile_slider.setToolTip(
            "How much of the profile may saturate. With a gain curve in the processing "
            "steps, this is measured as if the gain curve were switched off, so the curve "
            "brightens or darkens parts of the profile against a fixed scale."
        )
        # M5 follow-up (Finding 1): a lower percentile clips more of the
        # signal, which saturates more samples to black/white -- "more
        # gained" in the user's words. The intuitive drag direction is
        # therefore backwards from the slider's own min/max: dragging
        # right should LOWER the percentile. `setInvertedAppearance` only
        # flips which physical end of the widget the minimum/maximum are
        # drawn at (and which way a mouse drag or arrow key moves the
        # value) -- it leaves `value()`/`setValue()` semantics completely
        # alone, so `percentile` below still reads the slider's own value
        # directly and still returns the true percentile, exactly as
        # `RadargramImage` requires. An explicit inverse mapping (e.g.
        # `percentile = (minimum + maximum - value) / 10.0`) was the other
        # option the brief allowed, but it would make `value()` mean
        # something other than "percentile x 10" everywhere else this
        # slider is touched (tests included) for no benefit here.
        self.percentile_slider.setInvertedAppearance(True)
        self.percentile_slider.setValue(990)
        self.percentile_label = QLabel("99.0 %")
        bar.addWidget(self.percentile_slider)
        bar.addWidget(self.percentile_label)
        # Spectrum's own display controls, in the same place, shown only while it is active:
        # a range in dB (right shows more of the weak end) and the single-sided tables.
        self.spectrum_range_slider = _GainSlider()
        self.spectrum_range_slider.setRange(*SPECTRUM_RANGE_DB)
        self.spectrum_range_slider.setValue(SPECTRUM_DEFAULT_DB)
        self.spectrum_range_slider.setToolTip(SPECTRUM_RANGE_TIP)
        self.spectrum_range_label = QLabel(f"{SPECTRUM_DEFAULT_DB} dB")
        bar.addWidget(self.spectrum_range_slider)
        bar.addWidget(self.spectrum_range_label)
        self.spectrum_range_slider.hide()
        self.spectrum_range_label.hide()
        self.colormap_combo = _PaletteCombo()
        # Radargram amplitude is bipolar; the unipolar tables (M10, for
        # horizontal slices) don't belong here -- amp_heat on bipolar data
        # is a configuration error, and amp_black_high/amp_white_high are
        # pixel-identical to grey_black_high/grey_white_high already in
        # this list.
        self.colormap_combo.addItems(colormap_names(unipolar=False))
        self.colormap_combo.setCurrentText(DEFAULT_COLORMAP)
        bar.addWidget(self.colormap_combo)
        self.spectrum_colormap_combo = _PaletteCombo()
        self.spectrum_colormap_combo.addItems(colormap_names(unipolar=True))
        self.spectrum_colormap_combo.setCurrentText(SPECTRUM_DEFAULT_COLORMAP)
        self.spectrum_colormap_combo.hide()
        bar.addWidget(self.spectrum_colormap_combo)
        # A display setting, so it sits with the colormap, not with Fit and 1:1.
        # The attribute keeps its old name; it is a checkbox now.
        self.slice_band_button = QCheckBox("Show slice band")
        remembered = profile_settings().value(SLICE_BAND_KEY, True)
        # A value that is not a bool (or "true"/"false") means shown.
        self.slice_band_button.setChecked(str(remembered).lower() != "false")
        bar.addWidget(self.slice_band_button)
        # Shown only while a cut is on screen (`_set_cut_chrome`); one choice for every cut.
        self.cut_mode_box = QWidget()
        mode_row = QHBoxLayout(self.cut_mode_box)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.addWidget(QLabel("Section from"))
        self.cut_mode_combo = QComboBox()
        for mode in MODES:
            self.cut_mode_combo.addItem(CUT_MODE_LABELS[mode], mode)
        self.cut_mode_combo.setToolTip(CUT_MODE_TIP)
        self.cut_mode_combo.setCurrentIndex(MODES.index(remembered_cut_mode()))
        mode_row.addWidget(self.cut_mode_combo)
        self.cut_mode_box.hide()
        bar.addWidget(self.cut_mode_box)
        # Finding 7 (M7 walkthrough re-review, third round): the preview
        # marker moved out of this row entirely -- see `_show_line`'s
        # `is_preview` parameter, which marks it in the window title
        # instead (`nsgeo Profile · PREVIEW: <name> · N traces`). Findings
        # 2 and 5 chased a label that could not both fit here AND stay
        # visible: reordered past a stretch, it still shifted the buttons
        # at a realistic dock width; given a fixed width instead, it
        # raised the dock's own minimum width and clipped its neighbours
        # permanently; made to elide gracefully, it elided to an empty
        # string at 900px -- there was simply no room in this row to hold
        # it, visibly, ever. The title bar already names the line and
        # costs no layout at all. `difference_label` was never part of
        # the complaint -- it goes back to exactly where it sat before
        # any of this: a plain `QLabel`, immediately before `fit_button`.
        self.difference_label = QLabel("")
        bar.addWidget(self.difference_label)
        self.fit_button = _FitButton()
        self.fit_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.fit_menu = QMenu(self.fit_button)
        self.fit_menu.setToolTipsVisible(True)
        self.fit_all_action = self.fit_menu.addAction("Fit")
        self.fit_all_action.setToolTip("The whole line across and the whole record down")
        self.fit_width_action = self.fit_menu.addAction("Fit width")
        self.fit_width_action.setToolTip("The whole line across; keeps the time zoom")
        self.fit_height_action = self.fit_menu.addAction("Fit height")
        self.fit_height_action.setToolTip("The whole record down; keeps the zoom along the line")
        self.fit_button.setMenu(self.fit_menu)
        # Not remembered between sessions: a new dock starts with Fit.
        # The button's width follows its default action's text, so a pick would
        # move the buttons after it. It asks for the width of its widest state,
        # recomputed on a font or style change, and gives way only when the bar
        # is squeezed (see `_FitButton`).
        self.fit_button.set_actions(
            (self.fit_height_action, self.fit_width_action, self.fit_all_action),
            self.fit_all_action,
        )
        self.one_to_one_button = QToolButton()
        self.one_to_one_button.setText("1:1")
        bar.addWidget(self.fit_button)
        bar.addWidget(self.one_to_one_button)
        self.trim_button = QToolButton()
        self.trim_button.setText("Trim traces")
        self.trim_button.setCheckable(True)
        self.trim_button.setEnabled(False)  # a line, not a cut, must be open
        self.trim_button.setToolTip(TRIM_TIP)
        bar.addWidget(self.trim_button)
        self.channel_combo = QComboBox()
        self.channel_combo.hide()
        bar.addWidget(self.channel_combo)
        # Deferred: slices_dock imports grid_velocity_label from this module,
        # so a module-level import of ElidedLabel would be circular.
        from nsgeo_qgis.ui.slices_dock import ElidedLabel

        self.velocity_label = ElidedLabel("")
        self.velocity_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.velocity_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._velocity_click = _ClickFilter(self)
        self.velocity_label.installEventFilter(self._velocity_click)
        self.velocity_menu: QMenu | None = None
        self._velocity_quantity = self._remembered_velocity_quantity()
        # The two halves of the velocity read-out, "v = 0.080 m/ns" and its
        # source "Grid A", with the wavelength (#315) put between them.
        self._velocity_value = ""
        self._velocity_source = ""
        self._velocity_m_ns: float | None = None
        # The raw record the line's frequency was last measured on, the
        # bandpasses it went through, and that frequency (see
        # `_line_frequency_mhz`).
        self._frequency_memo: (
            tuple[weakref.ReferenceType[Radargram], tuple[Any, ...], float | None] | None
        ) = None
        bar.addWidget(self.velocity_label, 1)
        layout.addLayout(bar)
        # Parented to `body`, which this dock owns via setWidget() below --
        # not a top-level, parentless widget the way a naive test fixture
        # might build one (see the module docstring). The strip sits beside
        # the viewer in its own row so both share the same vertical space
        # and the strip can borrow the viewer's own ViewTransform for its
        # time axis (see _sync_strip_mapping).
        viewer_row = QHBoxLayout()
        viewer_row.setSpacing(0)
        self.view = ProfileView(body)
        self.axis_menu: QMenu | None = None
        # A remembered unit that is not one of the three means the default.
        self.view.set_axis_units(
            self._remembered_axis_unit(LEFT_AXIS_KEY, "ns"),
            self._remembered_axis_unit(RIGHT_AXIS_KEY, "m"),
        )
        viewer_row.addWidget(self.view, 1)
        self.gain_strip = GainStrip(body)
        self.gain_strip.hide()
        viewer_row.addWidget(self.gain_strip)
        layout.addLayout(viewer_row, 1)
        # The velocity-fit strip: read-out, warning and four buttons, shown
        # only while velocity mode is on. The read-out is monospaced and
        # formatted to a fixed width because Qt has no tabular figures.
        self.velocity_strip = QWidget(body)
        strip = QHBoxLayout(self.velocity_strip)
        strip.setContentsMargins(0, 0, 0, 0)
        self.velocity_readout = QLabel("")
        self.velocity_readout.setStyleSheet("font-family: monospace")
        self.velocity_readout.setWordWrap(True)
        self.velocity_note = QLabel("")
        self.velocity_note.setWordWrap(True)
        self.apply_line_button = QPushButton("Apply to line")
        self.apply_grid_button = QPushButton("Apply to grid")
        self.save_fit_button = QPushButton("Save fit")
        self.clear_velocity_button = QPushButton("Clear")
        strip.addWidget(self.velocity_readout, 2)
        strip.addWidget(self.velocity_note, 1)
        for button in (
            self.apply_line_button,
            self.apply_grid_button,
            self.save_fit_button,
            self.clear_velocity_button,
        ):
            strip.addWidget(button)
        self.velocity_strip.hide()
        layout.addWidget(self.velocity_strip)
        # The trim strip floats over the bottom of the profile (walkthrough F2), so turning
        # Trim traces on never resizes the view or changes its scale. It and the velocity
        # strip never show together.
        self.trim_strip = TrimStrip(self.view)
        self.trim_strip.hide()
        self.view.set_bottom_overlay(self.trim_strip)
        self.setWidget(body)

        self.percentile_slider.valueChanged.connect(self._display_changed)
        self.colormap_combo.currentTextChanged.connect(self._display_changed)
        self.one_to_one_button.clicked.connect(self.view.true_scale)
        self.fit_all_action.triggered.connect(self.view.fit)
        self.fit_width_action.triggered.connect(self.view.fit_width)
        self.fit_height_action.triggered.connect(self.view.fit_height)
        self.fit_menu.triggered.connect(self._on_fit_picked)
        self.slice_band_button.toggled.connect(self._on_slice_band_toggled)
        self.cut_mode_combo.currentIndexChanged.connect(self._on_cut_mode_changed)
        self.channel_combo.currentIndexChanged.connect(self._channel_changed)
        self.view.trace_hovered.connect(self._hovered)
        self.view.range_selected.connect(self._range_selected)
        self.view.selection_cleared.connect(self._selection_cleared)
        self.view.pick_requested.connect(self._pick)
        self.view.pick_delete_requested.connect(self._on_pick_delete_requested)
        self.view.undo_key_pressed.connect(self._on_undo_key)
        self.view.velocity_point_requested.connect(self._on_velocity_point_requested)
        self.view.velocity_point_discarded.connect(self._on_velocity_point_discarded)
        self.view.velocity_box_drawn.connect(self._on_velocity_box_drawn)
        self.view.velocity_mode_requested.connect(self.velocity_mode_requested)
        self.apply_line_button.clicked.connect(self._apply_velocity_to_line)
        self.apply_grid_button.clicked.connect(self._apply_velocity_to_grid)
        self.save_fit_button.clicked.connect(self._save_velocity_fit)
        self.clear_velocity_button.clicked.connect(self._clear_velocity_points)
        self.view.view_changed.connect(self._sync_strip_mapping)
        self.view.axis_menu_requested.connect(self._on_axis_menu_requested)
        self._velocity_click.clicked.connect(self._on_velocity_menu_requested)
        # True scale depends on the window (a flat stretch has no metres).
        self.view.view_changed.connect(self._sync_true_scale_button)
        self.view.cutoff_dragged.connect(self._on_cutoff_dragged)
        self.gain_strip.points_changed.connect(self.gain_points_changed.emit)
        self.gain_strip.reset_requested.connect(self.gain_reset_requested.emit)
        self.trim_button.toggled.connect(self._on_trim_toggled)
        self.spectrum_range_slider.valueChanged.connect(self._display_changed)
        self.spectrum_colormap_combo.currentTextChanged.connect(self._display_changed)
        self.trim_strip.trim_row_selected.connect(self._on_strip_row_selected)
        self.trim_strip.trim_requested.connect(self._on_trim_requested)
        self.trim_strip.keep_requested.connect(self._on_keep_requested)
        self.trim_strip.undo_requested.connect(self._on_undo_requested)
        self.trim_strip.not_a_carry_requested.connect(self._on_not_a_carry_requested)
        self.trim_strip.real_carry_requested.connect(self._on_real_carry_requested)
        self.view.trim_row_clicked.connect(self._on_trim_row_clicked)
        self.view.trim_dragged.connect(self._on_trim_dragged)
        self.view.trim_edge_moved.connect(self._on_trim_edge_moved)

        session.line_opened.connect(self._on_line_opened)
        session.line_loaded.connect(self._on_line_loaded)
        session.stack_changed.connect(self._on_stack_changed)
        session.picks_changed.connect(self._on_picks_changed)
        session.trace_changed.connect(self._on_trace_changed)
        session.selection_changed.connect(self._on_selection_changed)
        session.lines_changed.connect(self._refresh_velocity)
        session.grids_changed.connect(self._refresh_velocity)
        session.lines_changed.connect(self._on_geometry_changed)
        session.grids_changed.connect(self._on_geometry_changed)
        session.site_closed.connect(self._clear)
        session.preview_changed.connect(self._on_preview_changed)
        session.trims_changed.connect(self._on_trims_changed)
        session.carries_changed.connect(self._on_carries_changed)
        self._sync_slice_band_button()
        self._sync_true_scale_button()

    def set_cut_sections(self, sections: CutSections) -> None:
        """Where a cut's section comes from. Its `section_changed` redraws the cut on show.
        The remembered *Section from* choice is applied to it first."""
        self._cut_sections = sections
        sections.set_mode(self.cut_mode)
        sections.section_changed.connect(self._on_section_changed)

    @property
    def cut_mode(self) -> str:
        """Where every cut's section comes from: "lines" or "slice" (#215)."""
        mode = self.cut_mode_combo.currentData()
        return mode if mode in MODES else MODE_LINES

    def _on_cut_mode_changed(self, _index: int) -> None:
        """Remember the choice and hand it to the sections, which redraw every cut."""
        try:
            mode = self.cut_mode
            profile_settings().setValue(CUT_MODE_KEY, mode)
            if self._cut_sections is not None:
                self._cut_sections.set_mode(mode)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not change where cuts come from: {exc}", Qgis.MessageLevel.Critical)

    def _on_section_changed(self, key: str) -> None:
        """A shown cut's section moved (a setting, the source, the cut): show it again."""
        if key != self._key:
            return
        try:
            self._show_line(key, is_preview=self._preview_key is not None)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not redraw cut {key!r}: {exc}", Qgis.MessageLevel.Critical)

    # ---- display settings ---------------------------------------------
    @property
    def percentile(self) -> float:
        return self.percentile_slider.value() / 10.0

    @property
    def colormap_name(self) -> str:
        return self.colormap_combo.currentText()

    @property
    def _key(self) -> str | None:
        """The line being DISPLAYED -- the preview when there is one.

        Every read site in this file wants this: a stack_changed on the
        line currently on screen should re-render it whether that line is
        the working one or a preview, and `_on_trace_changed`'s key filter
        should reject the working line's cursor while a preview is up.
        The two assignment sites became `_working_key` instead.
        """
        return self._preview_key or self._working_key

    @property
    def _effective_difference_index(self) -> int:
        """`-1` while previewing: the difference view is a property of a
        step in the WORKING line's stack, and `_difference_index` indexes
        that stack. Computing it against a previewed line's stack would be
        an index into the wrong list -- at best an IndexError, at worst a
        plausible-looking image of the wrong subtraction. Kept separate
        from `_difference_index` itself so the mode is remembered and
        returns intact when the view snaps back (spec §3.3)."""
        return -1 if self._preview_key is not None else self._difference_index

    def _display_changed(self, *_: Any) -> None:
        self.percentile_label.setText(f"{self.percentile:.1f} %")
        self.spectrum_range_label.setText(f"{self.spectrum_range_slider.value()} dB")
        if self._cut_shown is not None:
            try:
                self._draw_cut()
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                _log(f"could not apply the display change: {exc}", Qgis.MessageLevel.Critical)
            return
        if self.image is None:
            return
        try:
            if isinstance(self.image, SpectrumImage):
                self.image = self.image.with_display(
                    float(self.spectrum_range_slider.value()),
                    self.spectrum_colormap_combo.currentText(),
                )
            else:
                self.image = self.image.with_display(self.percentile, self.colormap_name)
            self.view.set_image(self.image.image)
            self._push_headroom()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not apply the display change: {exc}", Qgis.MessageLevel.Critical)

    # ---- placement safety ----------------------------------------------
    def _safe_distance(self, line: Any) -> Any:
        """`Line.distance_along()` raises `ValueError` for a time-triggered
        acquisition (`traces_per_metre <= 0`): there is no geometry to
        offer. `SurveyDock` marks a line like this "unplaced" in the tree
        for the same reason (see its `_line_item`); here it just means the
        bottom axis falls back to a trace-index label instead of metres --
        not an error a signal-connected slot should ever see escape.
        """
        try:
            return line.distance_along()
        except ValueError:
            return None

    def _ruled(self, line: Any) -> RuledLine | None:
        """`line` on its grid's ruler (`SiteSession.ruled_for`, kept by the session, M17c
        Plan B): a tape line as placed, a GPS line in a grid it runs along. None off a ruler
        (a GPS line at an angle, in no grid or in one the site no longer has) and where
        `distance_along()` raises."""
        return self.session.ruled_for(line)

    def _ruler_for(self, line: Any, distance: Any) -> Ruler | None:
        """The ruler `line` is drawn against: its grid's, over every line on
        that grid running the same way, tape and GPS, each at the distance it is
        drawn at. None when there is nothing to rule against (no distance axis,
        no grid, a GPS line at an angle to it)."""
        if distance is None or len(distance) < 2:
            return None
        grid = self.session.grid_for_line(line)
        ruled = None if grid is None else self._ruled(line)
        if grid is None or ruled is None:
            return None
        axis = ruled.axis
        distances = []
        for other_key in self.session.keys_on_grid(grid.id):
            other = self.session.line_for_key(other_key)
            other_ruled = self._ruled(other)
            if other_ruled is not None and other_ruled.axis == axis:
                distances.append(other_ruled.distance)
        # While trimming the line is drawn by the wheel (F3), which a spin makes longer than
        # its true distance: the ruler takes that in, so no trace is pushed off its end.
        if self._trim_mode:
            true_axis = self._true_distance_axis(line, distance, log=False)
            wheel = self._wheel_distance(line, true_axis)
            if wheel is not None:
                distances.append(wheel[0])
        return ruler_for(grid, axis, distances)

    def _true_distance_axis(
        self, line: Any, distance: Any, *, log: bool = True
    ) -> TraceAxis | None:
        """The trace axis of `line`'s true-distance drawing, whether or not Trim traces is
        on: a GPS line's distance on its grid's ruler with the line's gap flags
        (`Line.gap_flags()`, which leave out rejected carries; M17c Plan B), or off a ruler
        its walked distance. None for a tape line, a
        line set to Even spacing, a line with no distance and any distance that cannot make
        one (logged); those draw one column per trace, with no gaps."""
        if distance is None or not isinstance(line.placement, TrackPlacement):
            return None
        if line.placement.even:
            return None  # Even spacing: one column per trace, as before M17c
        ruled = self._ruled(line)
        try:
            if ruled is not None:
                return TraceAxis.from_distance(ruled.distance, gaps=ruled.carries)
            return TraceAxis.from_distance(distance, gaps=line.gap_flags())
        except ValueError as exc:
            if log:
                _log(f"no trace axis for {line.path.name}: {exc}", Qgis.MessageLevel.Warning)
            return None

    def _wheel_distance(
        self, line: Any, true_axis: TraceAxis | None
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """While Trim traces is on, the distance a GPS line is drawn on: by the wheel, with
        the carries of its true-distance drawing `true_axis` kept as gaps at their length
        (walkthrough F3). None while it is off, and for a line whose true-distance drawing is
        one column per trace (a tape line, a cut, an Even line, a bad distance) or that has no
        usable traces per metre: those are drawn one column per trace. With the true
        distance's gap flags, which the wheel axis takes as they are. A line on its grid's
        ruler starts the wheel at its ruled start and runs it the ruled way
        (`wheel_on_ruler`), so it is mirrored as at true distance; its gaps are the line's
        gap flags (`Line.gap_flags()`), which leave out rejected carries."""
        if not self._trim_mode or line is None or true_axis is None:
            return None
        tpm = float(line.header.traces_per_metre)
        ruled = self._ruled(line)
        if ruled is not None:
            return wheel_on_ruler(line.distance_along(), ruled.distance, tpm, gaps=line.gap_flags())
        return wheel_with_carries(true_axis.distance, tpm, gaps=line.gap_flags())

    def _set_axes_holding(
        self,
        key: str,
        n_traces: int,
        n_samples: int,
        t0_ns: float,
        dt_ns: float,
        distance: Any,
        zero_ns: float = 0.0,
        open_top: float | None = None,
    ) -> None:
        """Set the view's axes for `key`, carrying the window over from
        whatever was showing. The only place the dock sets axes.

        The window is filed per ruler on leaving a view (`_held`), so it
        survives a line on another ruler in between; an axis shown whole is
        filed as whole (see `_file_window`). A zoom carries over in metres
        (down to `with_window`'s minimum span) with the time window clamped
        into the new line's record. Rule 1 puts back the very same transform
        object, so a re-render of an unchanged line leaves anything holding
        it (and the zoom itself) untouched.

        Between rules 1 and 2 sits the clock rule (spec §4.8, #163 item 2):
        the same line, same traces, dt, ruler and direction, but a different
        record start, length or `zero_ns` (a Time zero or cutoff edit, a step
        toggle) keeps the time zoom through `carry_time_window`. `zero_ns` is
        the zero of what is being drawn; the dock compares it with its own
        `_axes_zero` (set at the end of every call), because `_shown_radargram`
        is reassigned before this runs and cannot give the old zero. Header-only
        axes (`_axes_from_header`, set by `_take_down_picture`) are on the radar
        clock, not one the user zoomed on: when the previous axes were those,
        the clock rule is skipped so rule 2 holds the window and the load that
        follows does not move it.
        """
        view = self.view
        old = view.transform
        old_ruler = view.ruler
        old_key = self._axes_key
        was_header = self._axes_from_header
        # Spectrum (#34): the axes are in MHz while it is active. None of the carry rules
        # below may cross between the two modes, and each has its own held windows.
        spectrum = self.spectrum_active
        same_mode = spectrum == self._axes_spectrum
        held = self._held_spectrum if spectrum else self._held
        self._file_window()
        # A cut is not a line, and #67's ruler is a line's grid: a cut is drawn
        # against its own distance along the path (cut spec call 5).
        line = None if not key or is_cut_key(key) else self.session.line_for_key(key)
        # M17c Plan B: a line on its grid's ruler is drawn (and its window held) at its
        # metres on that ruler; for a tape line that is its distance, for a GPS line where
        # its traces fall along the grid axis it runs along. Not for a picture whose traces
        # are not the line's (`distance` None).
        ruled = None if line is None or distance is None else self._ruled(line)
        if ruled is not None and len(ruled.distance) == len(distance):
            distance = ruled.distance
        ruler = None if line is None else self._ruler_for(line, distance)
        true_axis = None if line is None else self._true_distance_axis(line, distance)
        # D5, as changed at the walkthrough (F3): while trimming, a GPS line is drawn by the
        # wheel with its carries as gaps, so spin traces spread out and what lines up with
        # what across a carry still shows. The drawing only: the line's source, and so its
        # processing, keeps its Spacing. The ruler takes the wheel's length in too
        # (`_ruler_for`), or a long spin would push the line's end off it.
        axis, drawn = true_axis, distance
        if self._trim_mode:
            axis = None
            wheel = self._wheel_distance(line, true_axis)
            if wheel is not None:
                try:
                    axis, drawn = TraceAxis.from_distance(wheel[0], gaps=wheel[1]), wheel[0]
                except ValueError as exc:
                    _log(f"no wheel axis for {line.path.name}: {exc}", Qgis.MessageLevel.Warning)
        view.set_axes(n_traces, n_samples, t0_ns, dt_ns, drawn, ruler, axis=axis)
        new = view.transform
        if not same_mode:
            pass  # a toggle: `_on_spectrum_toggled` sets the window itself
        elif (
            old is not None
            and new is not None
            and key == old_key
            and zero_ns == self._axes_zero
            and (new.n_traces, new.n_samples, new.bounds, new.mirrored, new.t0_ns, new.dt_ns)
            == (old.n_traces, old.n_samples, old.bounds, old.mirrored, old.t0_ns, old.dt_ns)
            and _same_axis(new.axis, old.axis)
        ):
            view.transform = old
        elif (
            old is not None
            and new is not None
            and key == old_key
            and not was_header
            and not is_cut_key(key)
            and self._axes_trim != self._trim_mode
            and (new.n_traces, new.dt_ns, new.mirrored) == (old.n_traces, old.dt_ns, old.mirrored)
        ):
            # Trim traces toggled on this line: its wheel and true layouts put a ruler's ends
            # at different traces, so keep the line's own trace window (the same traces), or
            # the new fit where the old one showed the whole line.
            kept = carry_time_window(old, new, self._axes_zero, zero_ns)
            if _shows_whole_line(old):
                kept = kept.with_window(new.trace_lo, new.trace_hi, kept.time_lo, kept.time_hi)
            view.transform = kept
            view.view_changed.emit()
            view.update()
        elif (
            old is not None
            and new is not None
            and key == old_key
            and not was_header
            and not is_cut_key(key)
            and (new.n_traces, new.dt_ns, new.bounds, new.mirrored)
            == (old.n_traces, old.dt_ns, old.bounds, old.mirrored)
        ):
            view.transform = carry_time_window(old, new, self._axes_zero, zero_ns)
            view.view_changed.emit()
            view.update()
        elif ruler is not None and ruler.key in held:
            self._apply_held(held[ruler.key], distance)
        elif (
            old is not None
            and ruler is None
            and old_ruler is None
            # A cut opens fitted to its own length (cut spec §4.3): another
            # cut's zoom, or a cut's t0 and dt on a line, is not carried over.
            and not is_cut_key(key)
            and not (old_key and is_cut_key(old_key))
            and (old.n_traces, old.n_samples, old.t0_ns, old.dt_ns)
            == (n_traces, n_samples, t0_ns, dt_ns)
            and _same_axis(new.axis, old.axis)
        ):
            view.transform = old
        # A spectrum first shown opens on its 60 dB extent, unless a window was carried or
        # held onto it (anything short of the whole record).
        t = view.transform
        if (
            open_top is not None
            and same_mode
            and (key != old_key or was_header)
            and t is not None
            and t.time_lo <= t.t0_ns + t.dt_ns / 2
            and t.time_hi >= t.t_end - t.dt_ns / 2
        ):
            view.transform = t.with_window(
                t.trace_lo, t.trace_hi, t.t0_ns, min(t.t_end, open_top + t.dt_ns / 2)
            )
            self._note_open_window()
            view.view_changed.emit()
            view.update()
        self._axes_key = key
        self._axes_zero = zero_ns
        self._axes_distance = None if distance is None else np.asarray(distance, dtype=float)
        self._axes_trim = self._trim_mode
        self._axes_from_header = False
        self._axes_spectrum = spectrum

    def _file_window(self) -> None:
        """File the window the view is showing under its ruler's key, with
        None for an axis it shows whole (the whole ruler, the whole record):
        a view at Fit is not a zoom, and filed as numbers it would crop a
        longer record or a grown ruler on the next line."""
        view = self.view
        t, ruler, m = view.transform, view.ruler, self._window_true_m()
        if t is None or ruler is None or m is None:
            return
        whole_x = _shows_whole_line(t)
        whole_t = t.time_lo <= t.t0_ns + t.dt_ns / 2 and t.time_hi >= t.t_end - t.dt_ns / 2
        opened = self._open_window
        if self._axes_spectrum and opened is not None:
            whole_t = whole_t or bool(np.allclose((t.time_lo, t.time_hi), opened))
        store = self._held_spectrum if self._axes_spectrum else self._held
        store[ruler.key] = (
            None if whole_x else m[0],
            None if whole_x else m[1],
            None if whole_t else t.time_lo,
            None if whole_t else t.time_hi,
        )

    def _note_open_window(self) -> None:
        t = self.view.transform
        self._open_window = None if t is None else (t.time_lo, t.time_hi)

    def _window_true_m(self) -> tuple[float, float] | None:
        """The view's window in true metres along the grid, ascending: through the shown
        line's true distance, not the view's, which is the wheel's while trimming (F3)."""
        t, d = self.view.transform, self._axes_distance
        if t is None or d is None or d.size < 2 or t.n_traces != d.size:
            return self.view.window_m()
        a, b = (float(metres_at(d, u)) for u in (t.trace_lo, t.trace_hi))
        return (min(a, b), max(a, b))

    def _apply_held(self, held: Any, distance: Any = None) -> None:
        """Put a filed window on the freshly fitted view: a None part keeps
        the fresh fit on that axis. Metres are true metres along the grid, put on the line
        through its true `distance` whichever layout is showing."""
        view = self.view
        new = view.transform
        lo_m, hi_m, t_lo, t_hi = held
        if new is None or (lo_m is None and t_lo is None):
            return
        if t_lo is None:
            t_lo, t_hi = new.time_lo, new.time_hi
        if lo_m is None:
            view.transform = new.with_window(new.trace_lo, new.trace_hi, t_lo, t_hi)
            view.view_changed.emit()
            view.update()
        elif distance is not None and len(distance) >= 2 and len(distance) == new.n_traces:
            a, b = (float(trace_units_at(distance, m)) for m in (lo_m, hi_m))
            view.transform = new.with_window(min(a, b), max(a, b), t_lo, t_hi)
            view.view_changed.emit()
            view.update()
        else:
            view.set_window_m(lo_m, hi_m, t_lo, t_hi)

    def _on_geometry_changed(self, *_: Any) -> None:
        """A grid or line edit can change the ruler of the line on show (a
        resize, an import past the edge): show it again, window held, so Fit
        follows without reopening."""
        try:
            key = self._key
            if key is None or not self.session.is_open:
                return
            try:
                line = self.session.line_for_key(key)
            except KeyError:
                return  # removed in the same change; line_opened follows
            # A label or an offset edit leaves the ruler alone but changes
            # what the title says, so a changed placement shows the line
            # again too (line editing spec §4.2).
            if (
                self._ruler_for(line, self._safe_distance(line)) != self.view.ruler
                or line.placement != self._shown_placement
            ):
                self._show_line(key, is_preview=self._preview_key is not None)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(
                f"could not follow the grid change in the profile: {exc}",
                Qgis.MessageLevel.Critical,
            )

    # ---- session events -------------------------------------------------
    def _on_line_opened(self, key: str) -> None:
        try:
            self._open(key)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(
                f"could not open line {key!r} in the profile view: {exc}",
                Qgis.MessageLevel.Critical,
            )

    def _open(self, key: str) -> None:
        # Opening ANY line -- including re-opening the same one, or none at
        # all -- always leaves the difference view off: the previous line's
        # step index means nothing on a different stack. Emitted only when
        # a difference view was actually showing (matches the symmetric
        # guard in current_radargram()'s except branch below), and before
        # `self._key` changes, so `diff_button`'s own uncheck -- routed
        # through `difference_toggled` back into `set_difference_index` --
        # still resolves against the line that was just showing a
        # difference, not whatever `key` is about to become. Left
        # unemitted (as before this fix), `diff_button` stayed checked
        # across a line switch while the view underneath had already gone
        # back to `result()`: the button claimed a mode that was off, and
        # the very next stack_changed re-armed it against a step index
        # that could belong to an entirely different stack.
        was_diff = self._difference_index >= 0
        # Points clicked on the previous line mean nothing on this one: a
        # hyperbola cannot span two lines, and a stale point would be fitted
        # as if it belonged here.
        self._velocity_points = []
        self._just_saved = None
        self._reset_box_state()
        self.view.set_velocity_fit([], [])
        self.view.set_saved_velocity_fits([])
        self._difference_index = -1
        self._difference_step = None
        self.difference_label.setText("")
        if was_diff:
            self.difference_cleared.emit()
        self._working_key = key or None
        self._sync_trim_button()
        if self._cut_aim is not None and self._cut_aim[0] != key:
            # Another line (or none) became the working one. A preview coming and going
            # does not come through here, so it leaves the target alone.
            self._cut_aim = None
        # Finding 2 (M7 final review): remove_line() resets ONLY the
        # dropped key's own current/preview fields (see its own docstring)
        # -- if the CURRENT line is removed while a DIFFERENT line is
        # being previewed, session.preview_key survives untouched, and
        # remove_line still emits line_opened("") (its ordering: current
        # first, THEN preview). Dropping `_preview_key` unconditionally
        # here used to blank the view and clear the banner while
        # session.display_key -- and the map marker -- kept naming the
        # previewed line: this dock desyncing from the very session it
        # mirrors. Every OTHER caller of line_opened has already reset
        # session.preview_key to None before emitting (open_line always
        # does, and remove_line does too whenever the removed line IS the
        # preview), so `key` is only ever falsy here WITH a live session
        # preview in exactly that one case -- checking the session instead
        # of assuming "opened means no preview" fixes it without touching
        # any other path.
        still_previewing = not key and self.session.is_open and self.session.preview_key is not None
        if not still_previewing:
            self._preview_key = None
            # A preview may have disabled the channel combo (see
            # `_enter_preview`); opening ANY line -- including via
            # promotion, which is how a preview ends without
            # `_exit_preview` ever running -- means no preview is up any
            # more, so re-enable it unconditionally rather than leave it
            # stuck disabled.
            self.channel_combo.setEnabled(True)
        # A deferred strip payload belongs to the line that was working
        # when it arrived. Promotion and a site close both change which
        # line that is, so the payload is not merely stale, it is wrong:
        # replaying it later would put another line's curve on the strip,
        # and a drag there writes through session.current_key. Dropped,
        # never replayed. (_exit_preview is the ONLY path that may replay
        # one, because there the working line has not changed.)
        self._deferred_strip = None
        if not key:
            if still_previewing:
                # The view, title/tooltip and disabled channel combo are
                # already showing exactly the surviving preview --
                # untouched above -- so there is nothing left to do beyond
                # the working line's own bookkeeping (difference index,
                # deferred strip), already cleared.
                return
            self._clear_view_only()
            return
        # C1: `SiteSession.open_line` resets `_current_trace`/`_selection`
        # to their cleared sentinels but emits neither `trace_changed` nor
        # `selection_changed` for that reset (only `line_opened`), and
        # `ProfileView.set_axes` -- called below either way -- touches
        # neither `_cursor` nor `_selection` either. Left alone, the
        # previous line's cursor and selection band carry across to this
        # one: the widget would go on showing state the session has
        # already discarded, which is exactly what routing all state
        # through `SiteSession` (see its own module docstring) exists to
        # prevent. Cleared explicitly, every time a line opens, regardless
        # of whether its profiles are loaded yet.
        self.view.set_cursor(-1)
        self.view.clear_selection()
        self._show_line(key)

    def _show_line(self, key: str, *, is_preview: bool = False) -> None:
        """Configure the view for `key`: title, direction, axes, image,
        channels, velocity. Shared by `_open` (the working line) and
        `_enter_preview`. Deliberately does NOT touch the difference view
        or the cursor/selection: those differ between the two callers,
        which is the whole reason this is a separate method.

        Finding 7 (M7 walkthrough re-review, third round): `is_preview`
        marks the window title -- `nsgeo Profile · PREVIEW: <name> · N
        traces`, the marker at the FRONT of the name so it cannot be lost
        to truncation on a narrow or tabbed dock -- and, alongside it,
        sets the dock's tooltip to the "select it on the map to work on
        it" hint (cleared otherwise). This is an explicit parameter, not
        a re-derivation from `self._preview_key`: at the moment
        `_enter_preview` calls this, `_preview_key` is already set to
        `key`, so re-deriving "is this a preview" from it here would
        still give the right answer today, but only by coupling this
        method to an assignment ordering that has already changed twice
        in this milestone. The caller already knows which case it is;
        saying so directly is the honest version.
        """
        if is_cut_key(key):
            self._show_cut(key, is_preview=is_preview)
            self._refresh_trim_rows()
            return
        self._set_cut_chrome(False)
        line = self.session.line_for_key(key)
        self._shown_placement = line.placement
        label = getattr(line.placement, "label", None) or line.path.stem
        shown = f"PREVIEW: {label}" if is_preview else label
        self.setWindowTitle(f"nsgeo Profile · {shown} · {line.n_traces} traces")
        self.setToolTip(
            f"Preview: {label} — select it on the map to work on it" if is_preview else ""
        )
        # The caption's arrow is the way the line was walked along its ruler: a GPS line
        # placement has no direction, but on a ruler it has one (M17c Plan B).
        ruled = self._ruled(line)
        direction = getattr(line.placement, "direction", 1) if ruled is None else ruled.direction
        self.view.set_direction(int(direction))
        self.image = None
        self.gain_strip.set_headroom(None)  # no image: no band, whichever slot runs first
        profiles = self.session.profiles_for(key)
        if profiles:
            self._configure_channels(len(profiles))
            self._render()
            if self.image is None:
                self._show_steps_refused(key, is_preview=is_preview)
        else:
            self.channel_combo.hide()
            # No `_render` on this branch, so nothing else would take down
            # the previous line's cutoff. The first hover over any line
            # lands here (its load starts on `preview_changed`), and a
            # load that fails stays here: left up, the line could be
            # dragged with nothing behind it to write to. `line_loaded`'s
            # render puts it back.
            self._take_down_picture(key, line)
            self._refresh_picks()  # no `_render` on this branch to do it
        self._refresh_velocity()
        self._refresh_trim_rows()

    def _take_down_picture(self, key: str, line: Any) -> None:
        """Take down what the last line left: its cutoff, its radargram and
        its picture, with the axes set for `line`'s own record."""
        self._cutoff_step = None
        self._shown_radargram = None
        self.view.set_cutoff(None)
        self.view.set_band_lines([])  # the last line's Bandpass, drawn until its render
        # Header axes are the radar clock, unless this same line's processed
        # picture was up (rule 1 puts the same transform back, or the clock
        # rule carries its window onto them): then the window is still the one the
        # user zoomed on, and the render that follows must carry it again.
        # Checked before the call, which resets the flag.
        from_processed = self._axes_key == key and not self._axes_from_header
        if self.spectrum_active:
            # In frequency units, so the window filed while it loads is in MHz too.
            n_freq, df = spectrum_size(line.header.n_samples, line.header.dt_ns)
            self._set_axes_holding(
                key, line.n_traces, n_freq, -df / 2, df, self._safe_distance(line)
            )
        else:
            self._set_axes_holding(
                key,
                line.n_traces,
                line.header.n_samples,
                line.header.position_ns,
                line.header.dt_ns,
                self._safe_distance(line),
            )
        self._axes_from_header = not from_processed  # also `_show_steps_refused`
        self.view.set_image(None)
        self.view.set_trimmed([(t.first, t.last) for t in line.trims])
        self._sync_true_scale_button()

    def _show_steps_refused(self, key: str, *, is_preview: bool) -> None:
        """The line's samples are here but its steps cannot run: say so
        instead of leaving the last line's picture up. Called when a line is
        shown or its samples arrive, never on a stack edit, where the last
        picture of the same line staying up is the point (#197).

        A line whose every trace is trimmed has no picture either, but `_render` has
        already said why (`_show_all_trimmed`): that message stays."""
        if self._every_trace_trimmed(key):
            return
        line = self.session.line_for_key(key)
        self._take_down_picture(key, line)
        # After the axes: `set_axes` resets the message to "loading…".
        self.view.set_message(
            PREVIEW_STEPS_REFUSED_TEXT.format(name=line_label(line))
            if is_preview
            else STEPS_REFUSED_TEXT
        )
        self._refresh_picks()

    # ---- cuts (cut spec §4.3, §4.4) ---------------------------------------
    def _set_cut_chrome(self, on: bool) -> None:
        """What a cut takes away and a line gives back: the palette (a slice cut
        uses the Slices panel's, plan call 5; a lines cut the profile's own, #215),
        the channels, the cutoff handle and the gain strip."""
        if not on:
            self._cut_shown = None
            self._cut_title = None
        else:
            # A cut is on its cube's clock, not any line's: no line's radargram
            # may leave its zero behind (cut spec call 18).
            self._shown_radargram = None
            self.view.set_trimmed([])  # a section has no trimmed traces
        # A lines cut is drawn like a line, with the profile's own colour table (#215).
        slice_cut = on and self.cut_mode == MODE_SLICE
        self.colormap_combo.setEnabled(not slice_cut)
        self.colormap_combo.setToolTip(PALETTE_ON_CUT_TIP if slice_cut else "")
        self.cut_mode_box.setVisible(on)
        self._sync_spectrum_state()
        if on:
            self.channel_combo.hide()
            self._cutoff_step = None
            self.view.set_cutoff(None)
            self.gain_strip.set_headroom(None)
            self.gain_strip.hide()

    def _cut_method_text(self, section: CutSection, *, is_preview: bool) -> str:
        if section.mode == MODE_LINES:
            return LINES_METHOD_TEXT.format(n=section.crossed)
        if not section.standing_in:
            return METHOD_LABELS[section.method]
        if is_preview:
            return KRIGING_PREVIEW_ON_PREVIEW
        done, total = section.solved
        if done >= total:
            return METHOD_LABELS["min_curvature"]
        if section.stopped:
            return KRIGING_PREVIEW_STOPPED.format(done=done, total=total)
        return KRIGING_PREVIEW_SOLVING.format(done=done, total=total)

    def _show_cut(self, key: str, *, is_preview: bool) -> None:
        """Show a cut's section, or the message that stands in for it.

        A preview never builds the grid's cube; opening the cut does, under a
        wait cursor (cut spec §5). Every time on a cut is on its cube's clock,
        so the slice band and the axes are drawn as they are.
        """
        cut = self.session.cut_for_key(key)
        sections = self._cut_sections
        result: CutSection | str = (
            "" if sections is None else sections.section(key, build_cube=not is_preview)
        )
        prefix = "PREVIEW: " if is_preview else ""
        head = f"nsgeo Profile · {prefix}cut: {cut.name} · {cut.grid_id}"
        tip = f"Preview: {cut.name} — select it to work on it" if is_preview else ""
        self._shown_placement = None
        if isinstance(result, str):
            self._clear_view_only()
            self._set_cut_chrome(True)
            self._cut_title = head
            self._cut_other_clock = 0
            self._apply_cut_title()
            self.setToolTip(tip)
            self.view.set_message(result)
            self._refresh_velocity()
            return
        section = result
        self._cut_shown = section
        self.image = None
        self._set_cut_chrome(True)
        suffix = SITE_VIEW_SUFFIX if section.source.scope == "site" else ""
        method = self._cut_method_text(section, is_preview=is_preview)
        self._cut_title = f"{head} · {cut.length_m:.1f} m · {method}{suffix}"
        self._apply_cut_title()
        self.setToolTip(tip)
        self.view.set_direction(1)
        z = section.z
        self._set_axes_holding(
            key,
            section.columns.distance_m.size,
            z.nz,
            z.t0_ns,
            z.dz_ns,
            section.columns.distance_m,
        )
        self._draw_cut()
        self._refresh_velocity()
        self._refresh_picks()
        if not is_preview:
            self._apply_cut_aim(key)

    def aim_at_cut_distance(self, key: str, distance_m: float) -> None:
        """Put the cursor on the column of cut `key` nearest `distance_m` along it: at once when
        that cut's section is on screen, else when `_show_cut` next shows it. The working line
        changing or closing drops the target; a preview never does."""
        # Connected across docks in `plugin.py`: guarded like `set_slice_band` below.
        try:
            self._cut_aim = (key, float(distance_m))
            if (
                self.shown_cut_section(key) is not None
                and key == self._working_key
                and self._preview_key is None
            ):
                self._apply_cut_aim(key)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not aim at the cut distance: {exc}", Qgis.MessageLevel.Critical)

    def _apply_cut_aim(self, key: str) -> None:
        """Move the cursor to the pending target when it is for `key`, then drop it. With no
        column to be found yet, the target is kept for the next show."""
        aim = self._cut_aim
        if aim is None or aim[0] != key:
            return
        sections = self._cut_sections
        # The same rule as the pick markers and the map link, so cursor and marker agree.
        column = None if sections is None else sections.column_at(key, aim[1])
        if column is None:
            return
        self._cut_aim = None
        self.session.set_trace(key, column)
        # A trace already at `column` emits nothing; a re-prepare may have cleared the cursor.
        self.view.set_cursor(column)

    def _apply_cut_title(self) -> None:
        """The one place a cut's window title is set: the text built for the
        section, then the picks left out for another clock, when there are any."""
        if self._cut_title is None:
            return
        n = self._cut_other_clock
        self.setWindowTitle(self._cut_title + (OTHER_CLOCK_SUFFIX.format(n=n) if n else ""))

    def _draw_cut(self) -> None:
        """Draw the shown section: `section_rgba8` makes blank columns and
        depths transparent, so the view's hatch shows through them."""
        section = self._cut_shown
        if section is None:
            self._sync_true_scale_button()
            return
        lines = section.mode == MODE_LINES
        # A lines cut is drawn like a line: the profile's colour table, signed (#215).
        rgba = section_rgba8(
            section.values,
            self.percentile,
            colormap(self.colormap_name if lines else section.source.palette),
            unipolar=False if lines else section.source.unipolar,
        )
        self.view.set_image(rgba_to_qimage(rgba))
        self._sync_true_scale_button()

    def _on_line_loaded(self, key: str) -> None:
        if key != self._key:
            return
        try:
            profiles = self.session.profiles_for(key) or []
            self._configure_channels(len(profiles))
            self._render()
            if self.image is None and not is_cut_key(key):
                self._show_steps_refused(key, is_preview=key == self._preview_key)
            self._refresh_wavelength()  # the samples it is measured on are here now
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not render line {key!r} once it loaded: {exc}", Qgis.MessageLevel.Critical)

    def _on_stack_changed(self, key: str) -> None:
        if key != self._key:
            return
        try:
            self._render()
            self._refresh_wavelength()  # a bandpass changes the frequency the line carries
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not re-render after a stack change: {exc}", Qgis.MessageLevel.Critical)

    def _on_picks_changed(self) -> None:
        try:
            self._refresh_picks()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not refresh the picks on the profile: {exc}", Qgis.MessageLevel.Critical)

    def _refresh_picks(self) -> None:
        """Put the DISPLAYED line's picks on the view.

        `self._key`, not `_working_key`: a preview shows the hovered
        line's own picks, because seeing what has been interpreted on a
        line is most of the point of glancing at it. That is not a breach
        of spec §3.3 -- reading is not authoring, and `session.picks.add_pick`
        refuses a preview independently. `picks_changed` carries no key
        (it is a "something changed" signal), so this recomputes from
        whatever is on screen rather than filtering on one.
        """
        key = self._key
        self._pick_ids = []
        if key is None:
            self.view.set_picks([])
            return
        if is_cut_key(key):
            points, ids, other = self._cut_pick_rows(key)
            self.view.set_picks(points)
            self._pick_ids = ids
            if other != self._cut_other_clock:
                self._cut_other_clock = other
                self._apply_cut_title()
            return
        shown = self.shown_zero_ns()
        rows = self.session.picks.picks_with_ids(key)
        # Each pick is placed by its radar time, whatever zero it was stored
        # against.
        self.view.set_picks([(p.trace, retime_ns(p.radar_ns, 0.0, shown)) for _, p in rows])
        self._pick_ids = [fid for fid, _ in rows]

    def shown_cut_section(self, key: str) -> CutSection | None:
        """The section on screen for cut `key`, or None when the dock shows
        none for it (a message, a line, another cut). A pick takes its
        distance from exactly these columns, the ones the user clicked."""
        shown = self._cut_shown
        return shown if shown is not None and shown.key == key else None

    def _cut_pick_rows(self, key: str) -> tuple[list[tuple[int, float]], list[int], int]:
        """A cut's picks as (column, time) on the section on screen, their row
        ids in the same order (#36), and how many were left out for being on
        another clock.

        A pick whose provenance `time_base` differs from the shown section's
        (a missing one reads as "radar") was made on a cube with another zero;
        its time means nothing on this axis, so it is counted, not drawn, and
        its row is untouched (cut spec call 18).

        A pick is a distance and a time (cut spec call 12), so its column is
        found afresh from the distance under the section's own step; the
        stored `trace` is never used. The time is drawn as stored: it is
        already on the cube's clock, as the section's axis is (call 18).
        Nothing is shown when no section is (a message, or no source).
        """
        sections = self._cut_sections
        shown = self.shown_cut_section(key)
        if sections is None or shown is None:
            return [], [], 0
        base = time_base_of_provenance(shown.provenance_json)
        placed: list[tuple[float, float]] = []
        ids: list[int] = []
        other = 0
        for fid, pick in self.session.picks.picks_with_ids(key):
            if pick.distance_m is None:
                continue
            if time_base_of_provenance(pick.stack_json) != base:
                other += 1
                continue
            placed.append((pick.distance_m, pick.time_ns))
            ids.append(fid)
        # One source lookup for every pick (#171 §5).
        columns = sections.columns_at(key, [d for d, _ in placed]) if placed else []
        if columns is None:
            return [], [], other
        return [(column, t) for column, (_, t) in zip(columns, placed)], ids, other

    def _on_trace_changed(self, key: str, index: int) -> None:
        if key != self._key:
            return
        try:
            self.view.set_cursor(index)
            self._push_trace()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not move the profile cursor: {exc}", Qgis.MessageLevel.Critical)

    def _on_selection_changed(self, key: str, a: int, b: int) -> None:
        if key != self._key:
            return
        try:
            self.view.set_selection(a, b)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the profile selection: {exc}", Qgis.MessageLevel.Critical)

    def _clear(self) -> None:
        # `_open` (the other place this dock forgets a line) resets the
        # same three pieces of difference-view bookkeeping; this path
        # must agree with it rather than leave `_difference_index` and
        # `diff_button` stuck on whatever they last were. `self._key` is
        # cleared first, so a `difference_cleared` emitted from here (and
        # any re-entrant `set_difference_index` it triggers) finds
        # `current_radargram()`'s own `self._key is None` check and
        # returns cleanly -- no re-entrant render to guard against here,
        # unlike `_open`'s ordering.
        self._working_key = None
        self._preview_key = None
        self._cut_aim = None
        self._shown_radargram = None
        # A deferred strip payload belongs to the line that was working
        # when it arrived. Promotion and a site close both change which
        # line that is, so the payload is not merely stale, it is wrong:
        # replaying it later would put another line's curve on the strip,
        # and a drag there writes through session.current_key. Dropped,
        # never replayed. (_exit_preview is the ONLY path that may replay
        # one, because there the working line has not changed.)
        self._deferred_strip = None
        was_diff = self._difference_index >= 0
        self._difference_index = -1
        self._difference_step = None
        self.difference_label.setText("")
        try:
            self._clear_view_only()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not clear the profile view: {exc}", Qgis.MessageLevel.Critical)
        # After the clear, which files the departing window: a window in
        # metres means nothing on another site.
        self._held = {}
        self._held_spectrum = {}
        # The service is closed with the site that asked it (and made again for the next).
        self.close_suggestions()
        self._suggestion_edges = {}
        if was_diff:
            self.difference_cleared.emit()

    def _clear_view_only(self) -> None:
        self._file_window()  # the next line on this ruler starts from it
        self._axes_key = None
        self._axes_zero = 0.0
        self._axes_distance = None
        self._axes_trim = False
        self._axes_from_header = False
        self._shown_radargram = None
        self.image = None
        self._set_cut_chrome(False)
        self.gain_strip.set_headroom(None)
        self.view.clear()
        self.setWindowTitle("nsgeo Profile")
        self.setToolTip("")
        self._velocity_value = ""
        self._velocity_source = ""
        self._velocity_m_ns = None
        self._frequency_memo = None
        self._show_velocity_text("")
        self._velocity_points = []
        self._just_saved = None
        self._reset_box_state()
        self._update_velocity_fit()
        self.channel_combo.hide()
        self._sync_true_scale_button()
        self._sync_trim_button()
        self._refresh_trim_rows()

    # ---- preview (M7, spec §3.3) ----------------------------------------
    def _on_preview_changed(self, key: str, trace: int) -> None:
        try:
            if key and key != self._working_key:
                if key == self._preview_key:
                    # Only the trace moved. MapLink (Tweak 1) now emits
                    # session.set_preview on every mouse move so the
                    # cursor tracks a previewed line smoothly without
                    # waiting for the dwell -- re-entering _enter_preview
                    # here on every one of those would rebuild the whole
                    # radargram per move (_show_line's `self.image = None`
                    # then `_render()`), even though the key has not
                    # changed. Measured end to end: 50 moves along a
                    # previewed 1300-trace line, 16.8 ms/move (4.9 ms at
                    # 240 traces) -- the exact renderer thrash the dwell
                    # exists to prevent, moved from the dwell's side to
                    # ours. _enter_preview's other effects (window title/
                    # tooltip, gain strip hidden, channel combo disabled,
                    # _strip_was_visible capture) were all already set
                    # when the preview first entered, and nothing about a
                    # trace move should disturb any of them.
                    self.view.set_cursor(trace)
                    return
                self._enter_preview(key, trace)
            else:
                # Either the preview was cleared, or the pointer is over
                # the line already being worked on -- which is not a
                # preview at all: marking the title as a preview and
                # hiding the gain strip for the line the user is editing
                # would be pure noise, and a re-render of what is already
                # on screen.
                self._exit_preview()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not show the preview of {key!r}: {exc}", Qgis.MessageLevel.Critical)

    def _enter_preview(self, key: str, trace: int) -> None:
        if self._preview_key is None:
            self._strip_was_visible = self.gain_strip.isVisible()
        self._preview_key = key
        self.gain_strip.hide()
        # Spec §3.3: a preview is never a write target. Unlike
        # set_trace/set_selection, session.set_channel has no current_key
        # guard of its own, so this is the only thing standing between a
        # hovered line's channel combo and a permanent change to which
        # channel it renders. Re-enabled in `_open` (promotion, or any
        # later line-open) and in `_exit_preview`.
        self.channel_combo.setEnabled(False)
        self.difference_label.setText("")
        # Finding 7 (M7 walkthrough re-review, third round): the preview
        # marker is the window title/tooltip now (see `_show_line`'s
        # `is_preview` parameter) -- there is no toolbar label left here
        # to set.
        self._show_line(key, is_preview=True)
        self.view.clear_selection()
        self.view.set_cursor(trace)

    def _exit_preview(self) -> None:
        if self._preview_key is None:
            return
        self._preview_key = None
        self.channel_combo.setEnabled(True)
        if self._working_key is None:
            self._clear_view_only()
            return
        self._show_line(self._working_key)
        self.view.set_cursor(self.session.current_trace)
        start, end = self.session.selection
        if start < 0 or end < 0:
            self.view.clear_selection()
        else:
            self.view.set_selection(start, end)
        deferred, self._deferred_strip = self._deferred_strip, None
        if deferred is not None:
            self.show_gain_strip(*deferred)  # not previewing now: takes the normal path
        elif self._strip_was_visible and not self.spectrum_active:
            self.gain_strip.show()
            self._push_headroom()
        self._strip_was_visible = False

    # ---- Spectrum (#34) ----------------------------------------------------
    @property
    def spectrum_on(self) -> bool:
        """Spectrum is asked for, whether or not a line is on show to take it."""
        return self._spectrum_on

    @property
    def spectrum_active(self) -> bool:
        """Spectrum is on and a line (not a cut) is on show."""
        key = self._key
        return self._spectrum_on and key is not None and not is_cut_key(key)

    def set_spectrum_mode(self, flag: bool) -> None:
        if bool(flag) == self._spectrum_on:
            return
        self._spectrum_on = bool(flag)
        self._on_spectrum_toggled()

    def _back_to_time_view(self) -> None:
        self.set_spectrum_mode(False)
        self.spectrum_off_requested.emit()

    def _sync_spectrum_state(self) -> None:
        """Swap the display controls to the active mode's, take spectrum mode off the
        view when it is not active, and say so when the active state changes."""
        active = self.spectrum_active
        self.percentile_slider.setVisible(not active)
        self.percentile_label.setVisible(not active)
        self.colormap_combo.setVisible(not active)
        self.spectrum_range_slider.setVisible(active)
        self.spectrum_range_label.setVisible(active)
        self.spectrum_colormap_combo.setVisible(active)
        if not active:
            self.view.set_spectrum(None)
            self.view.set_band_lines([])
        if active != self._spectrum_was_active:
            self._spectrum_was_active = active
            self.spectrum_mode_changed.emit(active)

    def _on_spectrum_toggled(self) -> None:
        """Show the line again in the other mode: the same traces across, the vertical
        axis opening on the spectrum's 60 dB extent or on the whole record. The gain strip
        hides in Spectrum and its latest request comes back after it."""
        try:
            old = self.view.transform
            self._sync_spectrum_state()
            key = self._key
            if key is None or is_cut_key(key) or not self.session.is_open:
                return
            if self.spectrum_active:
                self.gain_strip.hide()
            self._show_line(key, is_preview=self._preview_key is not None)
            view = self.view
            new = view.transform
            if new is not None:
                lo, hi = new.trace_lo, new.trace_hi
                if old is not None and old.n_traces == new.n_traces:
                    lo, hi = old.trace_lo, old.trace_hi
                top = new.t_end
                opened = self.spectrum_active and self._open_top is not None
                if opened:
                    top = min(new.t_end, self._open_top + new.dt_ns / 2)
                view.transform = new.with_window(lo, hi, new.t0_ns, top)
                if opened:
                    self._note_open_window()
                view.view_changed.emit()
                view.update()
            if not self.spectrum_active and self._preview_key is None:
                request = self._strip_request
                if request is not None and request[0] is not None:
                    self.show_gain_strip(*request)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not switch the spectrum view: {exc}", Qgis.MessageLevel.Critical)

    def set_pick_mode(self, flag: bool) -> None:
        """Turn the profile's pick mode on or off.

        A passthrough, deliberately: `plugin.py` owns the toolbar toggle
        and must not reach into `self.view` past the dock that owns it.
        `ProfileView.set_pick_mode` shipped in Plan 2 with no caller
        anywhere -- a manual tester found it, went looking for a pick
        mode, and concluded the build was broken rather than that the
        feature was unbuilt (spec §1, §6). This is its first consumer.

        Pick, Velocity and Trim traces are exclusive: Pick on turns Trim traces off.
        """
        if flag and self.trim_button.isChecked():
            self.trim_button.setChecked(False)
        self.view.set_pick_mode(bool(flag))

    def set_velocity_fit_mode(self, flag: bool) -> None:
        """Turn the profile's velocity-fit mode on or off, and show or hide
        the strip with it. Velocity on turns Trim traces off: the two strips share a
        place."""
        if flag and self.trim_button.isChecked():
            self.trim_button.setChecked(False)
        self._velocity_mode = bool(flag)
        if not self._velocity_mode:
            self._just_saved = None
            self._reset_box_state()
        self.view.set_velocity_fit_mode(self._velocity_mode)
        self.velocity_strip.setVisible(self._velocity_mode)
        self._update_velocity_fit()

    # ---- Trim traces (#241, spec §4.2) ----------------------------------------
    @property
    def trim_mode(self) -> bool:
        return self._trim_mode

    @property
    def suggestion_service(self) -> SuggestionService:
        """The background suggestions for this site's lines, made when first asked for."""
        if self._suggestions is None:
            self._suggestions = SuggestionService(self.session, self)
            self._suggestions.ready.connect(self._on_suggestions_ready)
        return self._suggestions

    def close_suggestions(self) -> None:
        """Stop the suggestion worker (site close, unload). The next ask makes a new one."""
        service, self._suggestions = self._suggestions, None
        if service is not None:
            service.close()

    def set_trim_mode(self, flag: bool) -> None:
        """Turn Trim traces on or off, as its button does."""
        self.trim_button.setChecked(bool(flag) and self.trim_button.isEnabled())

    def _sync_trim_button(self) -> None:
        """Enabled while a line, not a cut, is the working line; turned off when it goes."""
        key = self._working_key
        can = key is not None and not is_cut_key(key) and self.session.is_open
        self.trim_button.setEnabled(can)
        if not can and self.trim_button.isChecked():
            self.trim_button.setChecked(False)

    def _on_trim_toggled(self, on: bool) -> None:
        """The button: the mode, the strip in the velocity strip's place, and the line
        drawn again (one column per trace while on, D5)."""
        try:
            self._trim_mode = bool(on)
            self._trim_selected = None
            if on:
                if self._velocity_mode:
                    self.set_velocity_fit_mode(False)
                self.view.set_pick_mode(False)
            self.view.set_trim_mode(self._trim_mode)
            self.trim_strip.setVisible(self._trim_mode)
            key = self._key
            if key and not is_cut_key(key) and self.session.is_open:
                self._show_line(key, is_preview=self._preview_key is not None)
            else:
                self._refresh_trim_rows()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not switch Trim traces: {exc}", Qgis.MessageLevel.Critical)
        self.trim_mode_changed.emit(self._trim_mode)

    def _trim_entries_for(self, key: str | None) -> tuple[list[_TrimEntry], str]:
        """The strip's rows for the working line, ascending, and the header's count. None
        while Trim traces is off: suggestions show only while it is on (D3)."""
        if not self._trim_mode or key is None or is_cut_key(key) or not self.session.is_open:
            return [], ""
        try:
            line = self.session.line_for_key(key)
        except KeyError:
            return [], ""
        service = self.suggestion_service
        found = service.suggestions(key)
        if found is None:
            # `ready` can come back at once for a measured file; `_trim_refreshing` keeps
            # that from re-entering here.
            service.request([key])
            found = service.suggestions(key)
        entries = [
            _TrimEntry(StripRow(t.first, t.last, "trimmed", t.kind, t.reason), index=i)
            for i, t in enumerate(line.trims)
        ]
        entries += [
            _TrimEntry(StripRow(k.first, k.last, "kept", k.kind, k.reason), index=i)
            for i, k in enumerate(line.kept)
        ]
        for s in found or []:
            first, last = self._suggestion_edges.get((key, s.first, s.last), (s.first, s.last))
            entries.append(
                _TrimEntry(
                    StripRow(first, last, "suggested", "spin", s.reason), origin=(s.first, s.last)
                )
            )
        for c in line.carries():
            reason = CARRY_REASON.format(gps=c.gps_m, wheel=c.wheel_m)
            state = "not_carry" if c.rejected else "real_carry" if c.real else "carry"
            entries.append(
                _TrimEntry(
                    StripRow(c.first, c.last, state, "gps", reason), origin=(c.first, c.last)
                )
            )
        entries.sort(key=lambda e: (e.row.first, e.row.last))
        return entries, count_text([e.row for e in entries], computed=found is not None)

    def _refresh_trim_rows(self) -> None:
        """Give the strip and the outlines the working line's rows. A preview shows none: it
        is never a write target (spec §3.3)."""
        if self._trim_refreshing:
            return
        self._trim_refreshing = True
        try:
            entries, count = self._trim_entries_for(self._working_key)
            self._trim_entries = entries
            # The outlines hold only the rows that have one: a carry row is not drawn. The
            # view's index i is `entries[drawn[i]]`.
            drawn = [i for i, e in enumerate(entries) if e.row.state not in CARRY_STATES]
            self._trim_drawn = drawn
            selected = next(
                (
                    i
                    for i, e in enumerate(entries)
                    if (e.row.first, e.row.last) == self._trim_selected
                ),
                None,
            )
            if selected is None:
                self._trim_selected = None
            own = self._preview_key is None
            on_view = drawn.index(selected) if selected in drawn else None
            self.view.set_trim_rows(
                [
                    TrimRow(entries[i].row.first, entries[i].row.last, entries[i].row.state)
                    for i in drawn
                ]
                if own
                else [],
                on_view if own else None,
            )
            outlined = (
                entries[selected].row
                if own and selected is not None and entries[selected].row.state in CARRY_STATES
                else None
            )
            self.view.set_carry_outline(
                None if outlined is None else (outlined.first, outlined.last)
            )
            self.trim_strip.set_rows([e.row for e in entries], selected, count)
            self.view.place_overlay()  # its height follows its rows
        finally:
            self._trim_refreshing = False

    def _on_suggestions_ready(self, key: str) -> None:
        self.suggestions_ready.emit(key)
        if key != self._working_key or not self._trim_mode:
            return  # another line, or one removed since it was asked for
        try:
            self._refresh_trim_rows()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not show the trim suggestions: {exc}", Qgis.MessageLevel.Critical)

    def _on_trims_changed(self, key: str) -> None:
        """A trim edit. For a line whose samples are here, the session re-attaches its
        source before this and emits `stack_changed` after it, which draws the picture
        again; one whose samples have not arrived is shown again here, so its hatch and any
        "every trace is trimmed" message follow. Then the strip."""
        if key not in (self._key, self._working_key):
            return
        try:
            if key == self._key and not self.session.profiles_for(key):
                self._show_line(key, is_preview=self._preview_key is not None)
            self._refresh_trim_rows()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not follow the trim edit: {exc}", Qgis.MessageLevel.Critical)

    def _trim_entry(self, index: int) -> _TrimEntry | None:
        if self._preview_key is not None or self._working_key is None:
            return None
        return self._trim_entries[index] if 0 <= index < len(self._trim_entries) else None

    def _select_trim_row(self, index: int) -> _TrimEntry | None:
        entry = self._trim_entry(index)
        self._trim_selected = None if entry is None else (entry.row.first, entry.row.last)
        self._refresh_trim_rows()
        return entry

    def _on_trim_row_clicked(self, index: int) -> None:
        """A click on an outline selects it; a click off every outline (-1) selects none. The
        view's index counts only the outlines, so it is mapped to the strip's row first."""
        try:
            drawn = self._trim_drawn
            self._select_trim_row(drawn[index] if 0 <= index < len(drawn) else -1)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not select the outline: {exc}", Qgis.MessageLevel.Critical)

    def _on_strip_row_selected(self, index: int) -> None:
        """A row selected in the strip: its outline is selected and scrolled into view."""
        try:
            entry = self._select_trim_row(index)
            if entry is not None:
                self.view.show_traces(entry.row.first, entry.row.last)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not show the trim row: {exc}", Qgis.MessageLevel.Critical)

    def _trim_edit(self, what: str, edit: Callable[[str, _TrimEntry], None], index: int) -> None:
        entry = self._trim_entry(index)
        key = self._working_key
        if entry is None or key is None:
            return
        try:
            edit(key, entry)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not {what}: {exc}", Qgis.MessageLevel.Critical)
            self.error.emit(f"could not {what}: {exc}")

    def _on_trim_requested(self, index: int) -> None:
        """Trim a suggestion, at the edges dragged onto it."""

        def edit(key: str, entry: _TrimEntry) -> None:
            row = entry.row
            if row.state != "suggested" or entry.origin is None:
                return
            self._trim_selected = (row.first, row.last)
            self._suggestion_edges.pop((key, *entry.origin), None)
            self.session.line_corrections.trim(key, Trim(row.first, row.last, "spin", row.reason))

        self._trim_edit("trim the traces", edit, index)

    def _on_keep_requested(self, index: int) -> None:
        """Not filler on a suggestion: the stretch nsgeo suggested is remembered as looked at,
        so it is not suggested again (C4)."""

        def edit(key: str, entry: _TrimEntry) -> None:
            if entry.row.state != "suggested" or entry.origin is None:
                return
            first, last = entry.origin
            self._trim_selected = (first, last)
            self._suggestion_edges.pop((key, first, last), None)
            self.session.line_corrections.keep(key, Trim(first, last, "spin", entry.row.reason))

        self._trim_edit("keep the traces", edit, index)

    def _on_undo_requested(self, index: int) -> None:
        def edit(key: str, entry: _TrimEntry) -> None:
            if entry.row.state == "trimmed":
                self.session.line_corrections.undo_trim(key, entry.index)
            elif entry.row.state == "kept":
                self.session.line_corrections.undo_keep(key, entry.index)
            elif entry.row.state == "not_carry" and entry.origin is not None:
                self.session.line_corrections.set_not_a_carry(key, *entry.origin, False)
            elif entry.row.state == "real_carry" and entry.origin is not None:
                self.session.line_corrections.set_real_carry(key, *entry.origin, False)

        self._trim_edit("undo it", edit, index)

    def _on_not_a_carry_requested(self, index: int) -> None:
        """Not a carry on a carry row: its traces are placed by the GPS, with no gap."""

        def edit(key: str, entry: _TrimEntry) -> None:
            if entry.row.state == "carry" and entry.origin is not None:
                self.session.line_corrections.set_not_a_carry(key, *entry.origin, True)

        self._trim_edit("reject the carry", edit, index)

    def _on_real_carry_requested(self, index: int) -> None:
        """Real carry on a carry row: the cart was carried here; the gap stays and the row is
        no longer asked about."""

        def edit(key: str, entry: _TrimEntry) -> None:
            if entry.row.state == "carry" and entry.origin is not None:
                self.session.line_corrections.set_real_carry(key, *entry.origin, True)

        self._trim_edit("mark the carry", edit, index)

    def _on_carries_changed(self, key: str) -> None:
        """A carry row decided: the strip, its count and the outline follow."""
        if key != self._working_key:
            return
        try:
            self._refresh_trim_rows()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not follow the carry edit: {exc}", Qgis.MessageLevel.Critical)

    def _on_trim_dragged(self, first: int, last: int) -> None:
        """A drag across clean profile trims those traces at once, as the user's own (C10)."""
        key = self._working_key
        if not self._trim_mode or self._preview_key is not None or key is None:
            return
        try:
            self.session.line_corrections.trim(key, Trim(first, last, "yours"))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not trim the traces: {exc}", Qgis.MessageLevel.Critical)
            self.error.emit(f"could not trim the traces: {exc}")

    def _on_trim_edge_moved(self, index: int, first: int, last: int) -> None:
        """An outline's edge dragged: a trim moves (clamped to its neighbours); a suggestion
        takes the new edges for when it is trimmed. The view's index is mapped to the strip's
        row, as in `_on_trim_row_clicked`."""
        drawn = self._trim_drawn
        index = drawn[index] if 0 <= index < len(drawn) else -1

        def edit(key: str, entry: _TrimEntry) -> None:
            if entry.row.state == "trimmed":
                line = self.session.line_for_key(key)
                moved = move_trim(line.trims, entry.index, first, last)[entry.index]
                self._trim_selected = (moved.first, moved.last)
                self.session.line_corrections.move_trim(key, entry.index, first, last)
            elif entry.row.state == "suggested" and entry.origin is not None:
                self._suggestion_edges[(key, *entry.origin)] = (first, last)
                self._trim_selected = (first, last)
                self._refresh_trim_rows()

        self._trim_edit("move the edge", edit, index)

    def velocity_points(self) -> list[tuple[int, float]]:
        return list(self._velocity_points)

    def velocity_fit_result(self) -> HyperbolaFit | None:
        return self._velocity_fit

    def _refuse_velocity_edit_on_preview(self) -> bool:
        """True (after saying why) while a preview is displayed. A preview
        never authors data (spec §3.3, §4.3): `self._key` is the displayed
        line, and a click on it would otherwise be fitted against the
        working line's distances."""
        if self._preview_key is None:
            return False
        self.error.emit(
            "velocity points are collected on the working line; this is a preview — "
            "select the line on the map to work on it"
        )
        return True

    def _on_velocity_point_requested(self, trace: int, time_ns: float) -> None:
        try:
            if self._refuse_velocity_edit_on_preview():
                return
            if self.view.trimmed_run(int(trace)) is not None:
                return  # a trimmed trace takes no point, as Pick mode refuses it
            self._just_saved = None
            self._reset_box_state()
            self._velocity_points.append(
                (int(trace), float(retime_ns(float(time_ns), self.shown_zero_ns(), 0.0)))
            )
            self._update_velocity_fit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not add the velocity point: {exc}", Qgis.MessageLevel.Critical)

    def _reset_box_state(self) -> None:
        self._box_note = ""

    def _box_refusal(self) -> str:
        """Why a box cannot be traced now, or "" (the preview is refused apart,
        with an error). A cut never gets here in practice: Velocity is disabled
        on one, and `_velocity_axis` refuses it if it does."""
        if self._effective_difference_index >= 0:
            return "Cannot trace a difference view. Turn the difference off to trace."
        key = self._working_key
        if key is None or not self.session.is_open or is_cut_key(key):
            return ""
        for step, enabled in self.session.stack_for(key, insert=False).entries:
            if not enabled:
                continue
            if step.name == "migrate_fk":
                return (
                    f"Cannot trace with {step.title} on: it has already collapsed the "
                    "hyperbolas. Switch it off in the processing stack to trace, or click "
                    "the points by hand."
                )
            if step.name in ("amp_abs", "amp_square", "amp_envelope"):
                return (
                    f"Cannot trace with {step.title} on: it removes the edge the tracer "
                    "follows. Switch it off in the processing stack to trace, or click "
                    "the points by hand."
                )
        return ""

    def _on_velocity_box_drawn(
        self, first_trace: int, last_trace: int, top_ns: float, bottom_ns: float
    ) -> None:
        try:
            if self._refuse_velocity_edit_on_preview():
                return
            self._box_note = ""
            reason = self._box_refusal()
            if not reason:
                try:
                    self._trace_box(first_trace, last_trace, top_ns, bottom_ns)
                except ValueError as exc:
                    reason = (
                        NO_DISTANCE_CALIBRATION
                        if self._line_has_no_distance_calibration()
                        else str(exc)
                    )
            if reason:
                self._box_note = reason
            self._update_velocity_fit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not trace the box: {exc}", Qgis.MessageLevel.Critical)

    def _trace_box(
        self, first_trace: int, last_trace: int, top_ns: float, bottom_ns: float
    ) -> None:
        """Replace the working dots with the hyperbola traced in the box. Raises
        `ValueError` with the reason, leaving the dots as they were. A box across
        a carry is refused before anything is traced."""
        axis = self._velocity_axis()
        if axis.crosses_carry(first_trace, last_trace):
            raise ValueError(CROSSES_CARRY_BOX)
        distance = axis.metres
        rg = self._shown_radargram
        if rg is None:
            raise ValueError("no radargram is drawn")
        zero = self._line_zero()
        shown = rg.zero_ns
        # The box and the times are on the drawn axis; the fit's clock is the line's own.
        times = retime_ns(rg.times_ns(), shown, zero)
        data = rg.data
        keep = rg.trace_index  # original number of each drawn column; None is every trace
        if keep is not None:
            # A record with traces trimmed out: the tracer sees the kept columns only, each
            # at its own distance, and the box's edges (original numbers) are found among them.
            numbers = np.asarray(keep, dtype=int)
            distance = np.asarray(distance, dtype=float)[numbers]
            lo, hi = sorted((first_trace, last_trace))
            first_trace = int(np.searchsorted(numbers, lo))
            last_trace = int(np.searchsorted(numbers, hi, side="right")) - 1
            if last_trace < first_trace:
                raise ValueError("the box holds only trimmed traces")
        box = TraceBox(
            first_trace,
            last_trace,
            float(retime_ns(top_ns, shown, zero)),
            float(retime_ns(bottom_ns, shown, zero)),
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dots = trace_hyperbola(data, times, distance, box)
        finally:
            QApplication.restoreOverrideCursor()
        if keep is not None:
            dots = [(int(keep[tr]), t) for tr, t in dots]
        self._velocity_points = [(int(tr), float(retime_ns(t, zero, 0.0))) for tr, t in dots]
        self._just_saved = None

    def _on_velocity_point_discarded(self, index: int) -> None:
        try:
            if self._refuse_velocity_edit_on_preview():
                return
            if 0 <= index < len(self._velocity_points):
                del self._velocity_points[index]
                self._reset_box_state()
                self._update_velocity_fit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not discard the velocity point: {exc}", Qgis.MessageLevel.Critical)

    # ---- velocity fit: the unit boundary --------------------------------
    # The view speaks (trace, ns) and the core speaks (metres, ns); this is
    # the only place the two meet. `Line.measuring_axis()` carries the
    # traces-per-metre, start, direction and carries, so nothing here
    # re-derives them: a GPS line is measured by its wheel (#262).
    _CURVE_SAMPLES = 200

    def _velocity_axis(self, key: str | None = None) -> MeasuringAxis:
        """The measuring axis of line `key` (the working line by default):
        metres at each trace, and its carries. Raises `ValueError` for no open
        line (or site), a cut, a line with no distance calibration, and one too
        short to have a trace spacing."""
        key = self._working_key if key is None else key
        if key is None or not self.session.is_open:
            raise ValueError("no line is open")
        if is_cut_key(key):
            raise ValueError("a cut has no velocity fit")
        axis = self.session.line_for_key(key).measuring_axis()
        if len(axis.metres) < 2:
            raise ValueError("this line has fewer than two traces, so it has no trace spacing")
        return axis

    def velocity_points_in_metres(
        self, zero: float | None = None, axis: MeasuringAxis | None = None
    ) -> tuple[Any, Any]:
        """The working points as (metres along the line, two-way ns) arrays,
        in click order, so the first is still the apex guess. The times are on
        the line's own clock, the one its stack calls 0 (`zero`, when the
        caller already has it; `axis` likewise). Raises `ValueError`
        (`CROSSES_CARRY_POINTS`) for points either side of a carry."""
        if axis is None:
            axis = self._velocity_axis()
        traces = [t for t, _ in self._velocity_points]
        if traces and axis.crosses_carry(min(traces), max(traces)):
            raise ValueError(CROSSES_CARRY_POINTS)
        distance = axis.metres
        last = len(distance) - 1
        x_m = np.array([distance[min(max(t, 0), last)] for t, _ in self._velocity_points])
        if zero is None:
            zero = self._line_zero()
        t_ns = np.array(
            [float(retime_ns(ns, 0.0, zero)) for _, ns in self._velocity_points], dtype=float
        )
        return x_m, t_ns

    def _line_zero(self, key: str | None = None) -> float:
        """The radar-clock time line `key`'s own stack calls 0 (the working
        line by default; 0.0 when it is not known, as for a line with no time
        zero step)."""
        key = self._working_key if key is None else key
        if key is None or not self.session.is_open:
            return 0.0
        zero = self.session.line_zero(key)
        return 0.0 if zero is None else zero

    def _fit_model(self, key: str | None = None) -> tuple[float, float]:
        """The antenna separation and lead line `key`'s fits are measured
        with (the working line by default; `line_fit_model`, #296): (0, 0)
        for no line or a cut."""
        key = self._working_key if key is None else key
        if key is None or not self.session.is_open or is_cut_key(key):
            return 0.0, 0.0
        return line_fit_model(self.session, key)

    def _curve_traces(self, fit: HyperbolaFit, distance: Any) -> Any:
        """The trace positions `fit`'s curve is sampled at, ascending, across
        the whole line: placed in `distance`, the measuring axis's metres, by
        `hyperbola_sample_x`, so they crowd at the bend and the apex is one of
        them (#278). On a GPS line those metres step by the wheel, so a carry's
        one step holds as many samples as its metres."""
        last = len(distance) - 1
        d = np.asarray(distance, dtype=float)
        if last < 1 or not abs(d[-1] - d[0]) > 0:  # one trace, a still line or NaN
            return np.linspace(0.0, max(last, 0), self._CURVE_SAMPLES)
        metres = hyperbola_sample_x(fit, min(d[0], d[-1]), max(d[0], d[-1]), self._CURVE_SAMPLES)
        traces = np.asarray(metres_to_trace(d, metres), dtype=float)
        return np.sort(np.clip(traces, 0.0, float(last)))

    def velocity_curve_points(
        self,
        fit: HyperbolaFit,
        distance: Any = None,
        zero: float | None = None,
        key: str | None = None,
    ) -> list[tuple[float, float]]:
        """`fit`, which is on the line's clock, sampled across the line's traces
        as (trace, ns) pairs on the shown radargram's clock. `distance` is the
        line's measuring axis's metres when the caller already has them, so a
        loop over several fits does not rebuild them for each, and `zero` is the
        line's zero likewise. `key` is the line (the working line by default)."""
        if distance is None:
            distance = self._velocity_axis(key).metres
        if zero is None:
            zero = self._line_zero(key)
        traces = self._curve_traces(fit, distance)
        t = retime_ns(
            hyperbola_time(fit, trace_to_metres(distance, traces)),
            zero,
            self.shown_zero_ns(),
        )
        return [(float(a), float(b)) for a, b in zip(traces, t, strict=True)]

    def _remeasured_fits(
        self, axis: MeasuringAxis, zero: float, key: str | None = None
    ) -> list[StoredFit | None]:
        """Line `key`'s stored fits (the working line's by default), in the
        line's fit order, each measured with `axis` from `zero` and the line's
        antenna separation and lead (`fit_at_zero`), or None for one that
        cannot be (a carry between its points, among others). Measured again
        only when the line, its fits, its trimmed traces, the zero, the axis or
        the separation and lead changed."""
        key = self._working_key if key is None else key
        assert key is not None
        line = self.session.line_for_key(key)
        trimmed = line.trimmed_traces()  # a point on one is left out of the fit, and is drawn grey
        fits = tuple(line.velocity_fits.items())
        antsep, lead = self._fit_model(key)
        inputs = (
            key,
            fits,
            trimmed,
            zero,
            axis.metres.tobytes(),
            axis.carries.tobytes(),
            antsep,
            lead,
        )
        cached = self._remeasured
        if cached is not None and cached[0] == inputs:
            return cached[1]
        out: list[StoredFit | None] = []
        for _, f in fits:
            try:
                out.append(
                    fit_at_zero(
                        f, axis.metres, zero, trimmed, axis.carries, antsep_m=antsep, lead_ns=lead
                    )
                )
            except ValueError:
                out.append(None)
        self._remeasured = (inputs, out)
        return out

    def _saved_velocity_curves(
        self, zero: float | None = None, key: str | None = None
    ) -> list[list[tuple[float, float]]]:
        """Line `key`'s stored fits (the working line's by default) as (trace,
        ns) curves, an empty one for a fit that cannot be measured (so the
        curves keep the line's fit order). Empty for a line with no distance
        calibration, which could not have been fitted."""
        key = self._working_key if key is None else key
        if key is None or not self.session.is_open:
            return []
        if is_cut_key(key):
            return []
        try:
            axis = self._velocity_axis(key)
        except ValueError:
            return []
        distance = axis.metres
        if zero is None:
            zero = self._line_zero(key)
        curves = []
        for at_zero in self._remeasured_fits(axis, zero, key):
            if at_zero is None:
                curves.append([])  # keeps the curves aligned with the line's fit order
                continue
            curves.append(
                self.velocity_curve_points(
                    HyperbolaFit(
                        apex_x_m=float(trace_to_metres(distance, float(at_zero.apex_trace))),
                        t0_ns=at_zero.t0_ns,
                        v_m_ns=at_zero.v_m_ns,
                        v_stderr_m_ns=at_zero.v_stderr_m_ns,
                        rms_ns=at_zero.rms_ns,
                        n_points=len(at_zero.points),
                        antsep_m=at_zero.antsep_m,
                        lead_ns=at_zero.lead_ns,
                    ),
                    distance,
                    zero,
                    key,
                )
            )
        return curves

    def _saved_fit_points(self, key: str | None = None) -> list[tuple[int, float]]:
        """The clicked points of line `key`'s saved fits (the working line's by
        default), as (trace, ns on the shown clock). Empty for a cut."""
        key = self._working_key if key is None else key
        if key is None or not self.session.is_open:
            return []
        if is_cut_key(key):
            return []
        shown = self.shown_zero_ns()
        fits = self.session.line_for_key(key).velocity_fits
        return [(tr, float(retime_ns(t, 0.0, shown))) for f in fits.values() for tr, t in f.points]

    def _highlighted_index(self, shown: str | None = None) -> int | None:
        """Where the dialog's selected fit sits in `_saved_velocity_curves`,
        which follows the line's own fit order; None when it is not on line
        `shown` (the working line by default)."""
        shown = self._working_key if shown is None else shown
        if self._highlighted_fit is None or shown is None:
            return None
        if is_cut_key(shown):
            return None
        key, fit_id = self._highlighted_fit
        if key != shown:
            return None
        ids = list(self.session.line_for_key(key).velocity_fits)
        return ids.index(fit_id) if fit_id in ids else None

    def highlight_saved_fit(self, key: str, fit_id: str | None) -> None:
        """Draw `fit_id`'s curve bold while the velocity dialog has it
        selected, so its row can be matched to its curve; None to stop."""
        try:
            self._highlighted_fit = None if fit_id is None else (key, fit_id)
            self._update_velocity_fit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not highlight the fit: {exc}", Qgis.MessageLevel.Critical)

    # ---- reviewing a fit from a velocity dialog (#185) -----------------------
    def shown_key(self) -> str | None:
        """The line (or cut) on screen: the preview when there is one."""
        return self._key

    def navigation_widgets(self) -> list[QWidget]:
        """The widgets that pan and zoom the view: the view itself and the
        Fit and 1:1 buttons (the Fit button's menu is its child)."""
        return [self.view, self.fit_button, self.one_to_one_button]

    def begin_review(self) -> None:
        """Remember the working line and its view, and the windows held per
        ruler, for `end_review` to put back. Called once, as a velocity dialog
        opens, before any preview. With a (hover) preview already up, what is
        on screen is not the working line's view: no view is remembered then.
        Until `end_review` the view only pans and zooms (`set_navigate_only`)."""
        try:
            self.view.set_navigate_only(True)
            self._review_held = dict(self._held)
            self._review_snapshot = None
            if self._preview_key is None:
                self._review_snapshot = (self._working_key, self.view.transform)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not start the fit review: {exc}", Qgis.MessageLevel.Critical)

    def review_fit(self, key: str, fit_id: str) -> None:
        """Light `key`'s fit `fit_id`, draw `key`'s saved fits even on a
        preview, and frame the view on the fit: now if its picture is drawn,
        else after the render that draws it. `key` is the line shown."""
        try:
            self._review = (key, fit_id)
            self._highlighted_fit = (key, fit_id)
            self._frame_pending = True
            self._update_velocity_fit()
            self._frame_review()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not show the fit on the profile: {exc}", Qgis.MessageLevel.Critical)

    def end_review(self) -> None:
        """Unlight the fit, stop drawing saved fits on a preview, and put the
        working line's view back as `begin_review` found it, when the working
        line and its axes are still the ones it found. The windows held for
        other rulers go back too: a framed fit is not a zoom anyone chose. The
        view takes every gesture again."""
        try:
            self.view.set_navigate_only(False)
            self._review = None
            self._frame_pending = False
            self._highlighted_fit = None
            snapshot, self._review_snapshot = self._review_snapshot, None
            held, self._review_held = self._review_held, None
            if held is not None and self._preview_key is None:
                self._held = held
            self._update_velocity_fit()
            if snapshot is None or self._preview_key is not None:
                return
            key, before = snapshot
            now = self.view.transform
            if key != self._working_key or before is None or now is None:
                return
            if (before.n_traces, before.n_samples, before.t0_ns, before.dt_ns) != (
                now.n_traces,
                now.n_samples,
                now.t0_ns,
                now.dt_ns,
            ):
                return
            if (before.bounds, before.mirrored) != (now.bounds, now.mirrored) or not _same_axis(
                before.axis, now.axis
            ):
                return
            self.view.put_transform(before.resized(now.width, now.height))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not end the fit review: {exc}", Qgis.MessageLevel.Critical)

    def _saved_fits_key(self) -> str | None:
        """The line whose saved fits are drawn: the working line with no
        preview up, the previewed line when a review put it up, else none."""
        if self._preview_key is None:
            return self._working_key
        if self._review is not None and self._review[0] == self._preview_key:
            return self._preview_key
        return None

    def _frame_review(self) -> None:
        """Frame the reviewed fit (`ProfileView.frame_fit`) once its line's
        picture is drawn; a no-op otherwise. A fit that can no longer be
        measured is framed by its stored apex and points, with no velocity.
        Never raises: it runs at the end of every render."""
        try:
            self._frame_review_now()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not frame the fit on the profile: {exc}", Qgis.MessageLevel.Critical)

    def _frame_review_now(self) -> None:
        if not self._frame_pending or self._review is None:
            return
        key, fit_id = self._review
        if key != self._key or self._shown_radargram is None or self._axes_key != key:
            return
        if self._axes_from_header or not self.session.is_open:
            return
        line = self.session.line_for_key(key)
        stored = line.velocity_fits.get(fit_id)
        self._frame_pending = False
        if stored is None:
            return
        v: float | None = None
        apex = float(stored.apex_trace)
        try:
            axis = self._velocity_axis(key)
            antsep, lead = self._fit_model(key)
            at = fit_at_zero(
                stored,
                axis.metres,
                self._line_zero(key),
                line.trimmed_traces(),
                axis.carries,
                antsep_m=antsep,
                lead_ns=lead,
            )
            v, apex = at.v_m_ns, float(at.apex_trace)
        except ValueError:
            pass  # framed by its points, at the line's velocity
        traces = [tr + 0.5 for tr, _ in stored.points]
        if not traces:
            return
        self.view.frame_fit(apex + 0.5, (min(traces), max(traces)), v)

    def _velocity_time_zero_note(self, v_now: float | None, zero: float) -> str:
        """Why a fit's times may not be measured from the first break: said when
        the working line's own stack sets no time zero and its first break is
        more than half a sample from the radar's zero. Quiet otherwise.

        The first break is read from the stack's SOURCE, not its result: a
        background-removal or gain step can erase the direct wave, and the
        source is what a Time zero step placed first would actually pick. The
        figure imagines that step, so it is fitted with the line's antenna
        separation and the air wave's lead across it (#296)."""
        key = self._working_key
        if key is None or not self.session.is_open or is_cut_key(key):
            return ""  # a cut has no stack, and no velocity fit to explain
        stack = self.session.stack_for(key, insert=False)
        rg = stack.source
        if rg is None or stack.sets_time_zero():
            return ""
        first_break = first_break_ns(rg)
        v_from_break = None
        if v_now is not None and self._velocity_points:
            try:
                x_m, _ = self.velocity_points_in_metres(zero)
                shifted = np.array(
                    [float(retime_ns(t, 0.0, first_break)) for _, t in self._velocity_points]
                )
                antsep = self._fit_model()[0]
                v_from_break = fit_hyperbola(
                    x_m,
                    shifted,
                    float(x_m[0]),
                    antsep_m=antsep,
                    lead_ns=fit_lead_ns(antsep, True),
                ).v_m_ns
            except ValueError:
                v_from_break = None  # no corrected velocity
        return radar_clock_note(
            first_break, rg.dt_ns, v_now, v_from_break, quantity=self._velocity_quantity
        )

    def _update_velocity_fit(self) -> None:
        """Refit the working points and repaint the curve, read-out and
        buttons. Never raises: it runs from slots and from session signals."""
        try:
            self._velocity_fit = None
            curve: list[tuple[float, float]] = []
            zero = self._line_zero()  # once per repaint: a broken stack logs once
            try:
                # Built again below by the saved-fit state or the radar-clock note,
                # and by the saved curves: up to three times a repaint.
                axis: MeasuringAxis | None = self._velocity_axis()
            except ValueError:
                axis = None  # no fit can be made; the branches below say why
            saved, saved_reason = (None, "") if self._velocity_points else self._saved_fit_state()
            if not self._velocity_points:
                if saved is not None:
                    numbers = velocity_fit_text(saved.v_m_ns, self._velocity_quantity)
                    self.velocity_readout.setText(
                        f"Fit saved: {numbers}."
                        " Find it in the line's Set velocity override\u2026 dialog"
                        " (right-click the line in the Survey panel)."
                        " Click the profile to start the next hyperbola."
                    )
                elif saved_reason:
                    # Named, never shown with its stored numbers: they are not this
                    # line's measurement, and nothing applies them.
                    self.velocity_readout.setText(
                        f"The saved fit {saved_reason}."
                        " Find it in the line's Set velocity override\u2026 dialog"
                        " (right-click the line in the Survey panel)."
                        " Click the profile to start the next hyperbola."
                    )
                else:
                    self.velocity_readout.setText(
                        "Click the hyperbola's apex, then points down both limbs."
                        if self._working_key is not None and not is_cut_key(self._working_key)
                        else ""
                    )
            else:
                try:
                    if axis is None:
                        axis = self._velocity_axis()  # raises, with the reason
                    x_m, t_ns = self.velocity_points_in_metres(zero, axis)
                    antsep, lead = self._fit_model()
                    fit = fit_hyperbola(x_m, t_ns, float(x_m[0]), antsep_m=antsep, lead_ns=lead)
                    curve = self.velocity_curve_points(fit, axis.metres, zero)
                    self._velocity_fit = fit
                    readout = (
                        velocity_fit_text(fit.v_m_ns, self._velocity_quantity)
                        + f" · rms {fit.rms_ns:5.2f} ns · {fit.n_points:2d} pts"
                    )
                    if fit.antsep_m:
                        readout += f" · separation {round(fit.antsep_m, 3):g} m"
                    if poorly_constrained(fit.v_m_ns, fit.v_stderr_m_ns):
                        # Advice, not a gate (spec §5.4): sigma is what makes
                        # "the tool can tell you it fitted badly" true.
                        readout += (
                            ". The velocity is poorly constrained; try points "
                            "spread further along the limbs."
                        )
                    self.velocity_readout.setText(readout)
                except ValueError as exc:
                    if self._line_has_no_distance_calibration():
                        self.velocity_readout.setText(NO_DISTANCE_CALIBRATION)
                    else:
                        self.velocity_readout.setText(str(exc))
            time_zero_note = self._velocity_time_zero_note(
                None if self._velocity_fit is None else self._velocity_fit.v_m_ns, zero
            )
            gps_note = MEASURED_BY_GPS if axis is not None and axis.by_gps else ""
            self.velocity_note.setText(
                " ".join(n for n in (self._box_note, gps_note, time_zero_note) if n)
            )
            if self._preview_key is None and self._velocity_mode:
                shown = self.shown_zero_ns()
                self.view.set_velocity_fit(
                    [(tr, float(retime_ns(t, 0.0, shown))) for tr, t in self._velocity_points],
                    curve,
                )
            else:
                # The points and curve belong to the working line; painting
                # them over a hovered one would put them on the wrong axes.
                # With the mode off they are scratch marks with no control to
                # remove them. Saved fits, below, show regardless of mode.
                self.view.set_velocity_fit([], [])
            # Saved fits belong to the working line too, never a hovered one; a
            # preview a velocity dialog's review put up shows its line's own.
            fits_key = self._saved_fits_key()
            if fits_key is not None:
                fits_zero = zero if fits_key == self._working_key else self._line_zero(fits_key)
                self.view.set_saved_velocity_fits(
                    self._saved_velocity_curves(fits_zero, fits_key),
                    self._highlighted_index(fits_key),
                )
                self.view.set_saved_velocity_points(self._saved_fit_points(fits_key))
            else:
                self.view.set_saved_velocity_fits([])
                self.view.set_saved_velocity_points([])
            fit_ok = self._velocity_fit is not None
            can_apply = fit_ok or saved is not None
            self.apply_line_button.setEnabled(can_apply)
            self.save_fit_button.setEnabled(fit_ok)
            self.apply_grid_button.setEnabled(can_apply and self._working_grid_id() is not None)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the velocity fit: {exc}", Qgis.MessageLevel.Critical)

    def _saved_fit_now(self) -> StoredFit | None:
        """The fit Save fit just stored, measured as `_saved_fit_state` says;
        None when there is none to apply."""
        return self._saved_fit_state()[0]

    def _saved_fit_state(self) -> tuple[StoredFit | None, str]:
        """The fit Save fit just stored, measured with the line's measuring
        axis from its current time zero, if it is still the working line's and
        still in the store: `(fit, "")`.

        The store is asked rather than remembered, so a fit deleted from the
        velocity dialog meanwhile ends the state. The zero and the axis are
        asked too: a Time zero step added after the save moves the fit's
        numbers, and this is the number the read-out shows and Apply applies --
        the same one the velocity dialog shows and applies (`fit_at_zero`).

        A fit that now crosses a carry (saved while the line was Even, say)
        keeps the state, so the read-out can name why it is not applied:
        `(None, CROSSES_CARRY_FIT)`. Any other fit that can no longer be
        measured ends the state, as the dialog never applies one: `(None, "")`."""
        if self._just_saved is None:
            return None, ""
        key, fit_id = self._just_saved
        if key == self._working_key and self.session.is_open and not is_cut_key(key):
            line = self.session.line_for_key(key)
            stored = line.velocity_fits.get(fit_id)
            if stored is not None:
                zero = self.session.line_zero(key)
                if zero is None:
                    # The dialog's rule: an unknown zero shows the fit as stored.
                    return stored, ""
                try:
                    axis = self._velocity_axis()
                    antsep, lead = self._fit_model()
                    return (
                        fit_at_zero(
                            stored,
                            axis.metres,
                            zero,
                            line.trimmed_traces(),
                            axis.carries,
                            antsep_m=antsep,
                            lead_ns=lead,
                        ),
                        "",
                    )
                except ValueError as exc:
                    if str(exc) == CROSSES_CARRY_FIT:
                        return None, CROSSES_CARRY_FIT
                    # otherwise not measurable at this zero: never applied
        self._just_saved = None
        return None, ""

    def _line_has_no_distance_calibration(self) -> bool:
        if self._working_key is None or not self.session.is_open:
            return False
        if is_cut_key(self._working_key):
            return False
        try:
            self.session.line_for_key(self._working_key).distance_along()
        except ValueError:
            return True
        return False

    def _working_grid_id(self) -> str | None:
        if self._working_key is None or not self.session.is_open:
            return None
        if is_cut_key(self._working_key):
            return None
        grid = self.session.grid_for_line(self.session.line_for_key(self._working_key))
        return None if grid is None else str(grid.id)

    def _saved_record(self) -> tuple[str, float, VelocitySource] | None:
        """After Save fit, with no new points: the saved fit's line, its
        velocity at the line's current zero, and its record. None once that
        state has ended (the store is asked, so a deleted fit is never applied
        or named)."""
        saved = None if self._velocity_points else self._saved_fit_now()
        if saved is None or self._just_saved is None:
            return None
        key, fit_id = self._just_saved
        # One member, made by `fit` (grid velocity spec §7.4).
        record = fit_record(self.session, [(key, fit_id, saved)], applied_at=applied_now())
        return key, saved.v_m_ns, record

    def _stored_twin_record(self, key: str) -> VelocitySource | None:
        """The record for an unsaved working fit applied to its line: a stored
        fit with these very points, else none -- a bare "line override" is
        better than a provenance the velocity does not have. Same points, same
        fit: the working points and a stored fit's points are both on the radar
        clock, whatever the line's time zero is, so equal points are the same
        clicks. The fit is measured at the zero the working fit used, so the
        record copies the number applied."""
        points = tuple(self._velocity_points)
        line = self.session.line_for_key(key)
        stored = [i for i, f in line.velocity_fits.items() if f.points == points]
        if not stored:
            return None
        fit_id = stored[-1]
        try:
            axis = self._velocity_axis()
            antsep, lead = self._fit_model()
            at_zero = fit_at_zero(
                line.velocity_fits[fit_id],
                axis.metres,
                self._line_zero(),
                line.trimmed_traces(),
                axis.carries,
                antsep_m=antsep,
                lead_ns=lead,
            )
        except ValueError:
            return None  # not measurable at this zero: the dialog never applies it either
        return fit_record(self.session, [(key, fit_id, at_zero)], applied_at=applied_now())

    def _apply_velocity_to_line(self, *_: Any) -> None:
        try:
            saved = self._saved_record()
            if saved is not None:
                # Just saved: the working points are gone, and the stored fit
                # is the one being applied, with its record.
                key, v, record = saved
                self.session.line_velocity.apply_line_velocity(
                    key, VelocityModel.constant(v), record
                )
                return
            fit = self._velocity_fit
            working = self._working_key
            if fit is not None and working is not None:
                self.session.line_velocity.apply_line_velocity(
                    working,
                    VelocityModel.constant(fit.v_m_ns),
                    self._stored_twin_record(working),
                )
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not apply the velocity to the line: {exc}", Qgis.MessageLevel.Critical)

    def _apply_velocity_to_grid(self, *_: Any) -> None:
        """A saved fit is recorded as the grid's source; an unsaved working fit
        sets a bare number, with no record (grid velocity spec §7.4)."""
        try:
            grid_id = self._working_grid_id()
            if grid_id is None:
                return
            saved = self._saved_record()
            if saved is not None:
                _, v, record = saved
                self.session.apply_grid_velocity(grid_id, VelocityModel.constant(v), record)
                return
            fit = self._velocity_fit
            if fit is not None:
                self.session.apply_grid_velocity(grid_id, VelocityModel.constant(fit.v_m_ns), None)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not apply the velocity to the grid: {exc}", Qgis.MessageLevel.Critical)

    def _save_velocity_fit(self, *_: Any) -> None:
        """Store the fit on the line. Deliberately changes no velocity: a
        saved fit is a measurement, and applying it is a separate choice."""
        try:
            fit = self._velocity_fit
            key = self._working_key  # once: the store call below emits lines_changed
            if fit is None or key is None:
                return
            distance = self._velocity_axis().metres
            stored = StoredFit(
                t0_ns=fit.t0_ns,
                v_m_ns=fit.v_m_ns,
                v_stderr_m_ns=fit.v_stderr_m_ns,
                rms_ns=fit.rms_ns,
                apex_trace=round(float(metres_to_trace(distance, fit.apex_x_m))),
                points=tuple(self._velocity_points),
                fitted_at=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                zero_ns=self._line_zero(),
                antsep_m=fit.antsep_m,
                lead_ns=fit.lead_ns,
            )
            fit_id = self.session.line_velocity.add_velocity_fit(key, stored)
            # The points are spent: clear them, ready for the next hyperbola.
            # The read-out says where the fit went (`_update_velocity_fit`).
            self._velocity_points = []
            self._just_saved = (key, fit_id)
            self._reset_box_state()
            self._update_velocity_fit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not save the velocity fit: {exc}", Qgis.MessageLevel.Critical)

    def _clear_velocity_points(self, *_: Any) -> None:
        try:
            self._velocity_points = []
            self._just_saved = None
            self._reset_box_state()
            self._update_velocity_fit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not clear the velocity points: {exc}", Qgis.MessageLevel.Critical)

    # ---- rendering -------------------------------------------------------
    def set_difference_index(self, index: int) -> None:
        # `_open` and `current_radargram`'s except branch both already
        # set `_difference_index = -1` themselves before emitting
        # `difference_cleared`, which routes back here (via `diff_button`
        # unchecking itself and re-emitting `difference_toggled(-1)`) --
        # so that re-entrant call always arrives with the index unchanged.
        # Without this early-out, it re-rendered anyway: on an ordinary
        # line switch that alone re-rendered the OLD line one extra time
        # (a fresh RadargramImage, set_axes, set_image) before `_open`
        # went on to replace it, pure wasted work: and once the session
        # closes mid-switch, that re-entrant render runs against a stack
        # whose site is already gone, so it always raised and always got
        # logged Critical for an ordinary File > Close -- noise, not a
        # real failure, which is exactly what Critical is not for.
        if index == self._difference_index:
            return
        self._difference_index = index
        self._difference_step = None
        try:
            self._render()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not render the difference view: {exc}", Qgis.MessageLevel.Critical)

    def set_slice_band(self, lo_ns: float, hi_ns: float) -> None:
        # Connected directly to `SlicesDock.window_changed` in `plugin.py`,
        # same as every other cross-dock slot in this file (see the module
        # docstring, and `set_difference_index` just above) -- an
        # exception here never reaches `emit()`, it is swallowed locally
        # and reaches `qFatal()` in the CI container.
        try:
            self._slice_band = (lo_ns, hi_ns)
            self._sync_slice_band_button()
            self._push_slice_band()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not draw the slice band: {exc}", Qgis.MessageLevel.Critical)

    def set_cube_zero_lookup(self, fn: Callable[[str], float | None] | None) -> None:
        """How to find the zero of a line in the cube on screen (the slices dock's)."""
        self._cube_zero_lookup = fn

    def _push_slice_band(self) -> None:
        """Draw the stored cube-clock band on the clock of the line shown.

        The band is in the cube's time; the cube's own zero for the line on
        screen (else the shown radargram's) moves it onto the axis drawn."""
        if self._slice_band is None or not self.slice_band_button.isChecked():
            return
        if self._key is not None and is_cut_key(self._key):
            # A cut's axis is the cube's own clock: the band is drawn as it is
            # (cut spec call 18), whatever the lookup would say for the key.
            lo, hi = self._slice_band
            self.view.set_slice_band(float(lo), float(hi))
            return
        shown = self.shown_zero_ns()
        cube_zero = None
        if self._cube_zero_lookup is not None and self._key is not None:
            cube_zero = self._cube_zero_lookup(self._key)
        source = shown if cube_zero is None else cube_zero
        lo, hi = self._slice_band
        self.view.set_slice_band(
            float(retime_ns(lo, source, shown)), float(retime_ns(hi, source, shown))
        )

    def clear_slice_band(self) -> None:
        try:
            self._slice_band = None
            self.view.clear_slice_band()
            self._sync_slice_band_button()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not clear the slice band: {exc}", Qgis.MessageLevel.Critical)

    def _sync_true_scale_button(self) -> None:
        """Grey 1:1 where there is no velocity or no metres along the line."""
        try:
            ok = self.view.can_true_scale()
            self.one_to_one_button.setEnabled(ok)
            if ok:
                tip = TRUE_SCALE_TIP
            elif self.view.true_scale_window_is_flat():
                tip = TRUE_SCALE_FLAT_TIP
            else:
                tip = TRUE_SCALE_GREYED_TIP
            self.one_to_one_button.setToolTip(tip)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the 1:1 button: {exc}", Qgis.MessageLevel.Critical)

    def _sync_slice_band_button(self) -> None:
        """Grey the button while there is no window; the checked choice is kept."""
        has_window = self._slice_band is not None
        self.slice_band_button.setEnabled(has_window)
        self.slice_band_button.setToolTip(SLICE_BAND_TIP if has_window else SLICE_BAND_GREYED_TIP)

    def _remembered_axis_unit(self, key: str, default: str) -> str:
        value = profile_settings().value(key, default)
        return value if value in AXIS_UNITS else default

    def _on_axis_menu_requested(self, side: str, pos: QPoint) -> None:
        """Open the unit menu for one vertical axis. `popup`, not `exec`: a
        modal loop would hang offscreen; the menu is kept for tests."""
        try:
            if self.axis_menu is not None:
                self.axis_menu.hide()
                self.axis_menu.deleteLater()
            menu = QMenu(self.view)
            menu.setToolTipsVisible(True)
            current = self.view.axis_units[0 if side == "left" else 1]
            if self.spectrum_active:
                menu.addAction(BACK_TO_TIME_TEXT).triggered.connect(
                    lambda _=False: self._back_to_time_view()
                )
                menu.addSeparator()
            for text, unit in (("Time (ns)", "ns"), ("Samples", "sample"), ("Depth (m)", "m")):
                action = menu.addAction(text)
                action.setData(unit)
                action.setCheckable(True)
                action.setChecked(unit == current)
                if self.spectrum_active:
                    action.setEnabled(False)
                    action.setToolTip(SPECTRUM_AXIS_TIP)
                elif unit == "m" and not self.view.has_velocity:
                    action.setEnabled(False)
                    action.setToolTip(AXIS_DEPTH_GREYED_TIP)
                action.triggered.connect(lambda _=False, u=unit: self._set_axis_unit(side, u))
            self.axis_menu = menu
            menu.popup(pos)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not open the axis menu: {exc}", Qgis.MessageLevel.Critical)

    def _set_axis_unit(self, side: str, unit: str) -> None:
        try:
            left, right = self.view.axis_units
            if side == "left":
                left = unit
            else:
                right = unit
            self.view.set_axis_units(left, right)
            profile_settings().setValue(LEFT_AXIS_KEY if side == "left" else RIGHT_AXIS_KEY, unit)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not change the axis unit: {exc}", Qgis.MessageLevel.Critical)

    def _show_velocity_text(self, text: str, detail: str = "") -> None:
        """The toolbar's velocity, and a tooltip that names it whole (it may be
        elided), adds `detail` (the wavelength's frequency, #315) and says it can
        be clicked; no tooltip when there is none."""
        self.velocity_label.setText(text)
        hint = "\n".join(part for part in (text, detail, VELOCITY_CHOICE_TIP) if part)
        self.velocity_label.set_hint(hint if text else "", whole=True)

    def _refresh_wavelength(self) -> None:
        """Show the velocity with the wavelength at the line's centre frequency
        between it and its source (#315): `v = 0.080 m/ns · λ 0.21 m (Grid A)`.
        Before the source, because the label is cut from the right on a narrow
        panel and the source is the part least needed while interpreting.
        Without a frequency (no samples yet, a cut, a refusing bandpass) the
        read-out is the velocity and its source alone."""
        if not self._velocity_value:
            self._show_velocity_text("")
            return
        plain = f"{self._velocity_value} ({self._velocity_source})"
        try:
            measured = self._line_frequency_mhz() if self._velocity_m_ns is not None else None
            if measured is None or self._velocity_m_ns is None:
                self._show_velocity_text(plain)
                return
            f_mhz, bandpassed = measured
            lam = wavelength_m(self._velocity_m_ns, f_mhz)
            self._show_velocity_text(
                f"{self._velocity_value} · {wavelength_text(lam)} ({self._velocity_source})",
                wavelength_tip(f_mhz, lam, bandpassed=bandpassed),
            )
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._show_velocity_text(plain)
            _log(f"could not show the wavelength: {exc}", Qgis.MessageLevel.Critical)

    def _line_frequency_mhz(self) -> tuple[float, bool] | None:
        """The shown line's centre frequency, and whether a bandpass shaped it:
        measured on its raw record put through its enabled Bandpass steps and
        nothing else (`nsgeo.wavelength`), so it reads what the antenna puts
        into the ground as the bandpass lets it through. None for a cut, before
        the samples arrive, or when a bandpass refuses; the render reports that
        refusal, so it is not logged here.

        It only reads: a line with no processing yet gets no stack planted for
        it (`insert=False`), previewed or not. The result is kept against the
        raw record and the bandpasses' settings: a gain-curve drag sends
        `stack_changed` many times a second and changes neither, so the
        spectrum is not taken again. A weak reference, so a record the stack
        has dropped is not kept alive by this."""
        key = self._key
        if key is None or is_cut_key(key) or not self.session.is_open:
            return None
        stack = self.session.stack_for(key, insert=False)
        source = stack.source
        if source is None:
            return None
        bandpasses = enabled_bandpasses(stack)
        settings = tuple(tuple(sorted(step.params.items())) for step in bandpasses)
        memo = self._frequency_memo
        if memo is not None and memo[0]() is source and memo[1] == settings:
            f_mhz = memo[2]
        else:
            try:
                f_mhz = centre_frequency_mhz(measured_record(source, bandpasses))
            except ValueError:
                f_mhz = None  # kept too: a drag must not re-run a refusing bandpass
            self._frequency_memo = (weakref.ref(source), settings, f_mhz)
        return None if f_mhz is None else (f_mhz, bool(bandpasses))

    @property
    def velocity_quantity(self) -> str:
        """`"velocity"` or `"rdp"`: how every velocity in the panel is written."""
        return self._velocity_quantity

    def _remembered_velocity_quantity(self) -> str:
        value = profile_settings().value(VELOCITY_QUANTITY_KEY, QUANTITY_VELOCITY)
        return value if value in QUANTITIES else QUANTITY_VELOCITY

    def _on_velocity_menu_requested(self, pos: QPoint) -> None:
        """Open the velocity-or-RDP menu. Nothing to choose while no velocity
        is shown. `popup`, not `exec`, as the axis menu; kept for tests."""
        try:
            if not self.velocity_label.text():
                return
            if self.velocity_menu is not None:
                self.velocity_menu.hide()
                self.velocity_menu.deleteLater()
            menu = QMenu(self.velocity_label)
            for text, quantity in VELOCITY_QUANTITY_TEXTS:
                action = menu.addAction(text)
                action.setData(quantity)
                action.setCheckable(True)
                action.setChecked(quantity == self._velocity_quantity)
                action.triggered.connect(lambda _=False, q=quantity: self._set_velocity_quantity(q))
            self.velocity_menu = menu
            menu.popup(pos)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not open the velocity menu: {exc}", Qgis.MessageLevel.Critical)

    def _set_velocity_quantity(self, quantity: str) -> None:
        try:
            if quantity not in QUANTITIES:
                raise ValueError(f"unknown quantity {quantity!r}")
            self._velocity_quantity = quantity
            profile_settings().setValue(VELOCITY_QUANTITY_KEY, quantity)
            self._refresh_velocity()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not change how the velocity is shown: {exc}", Qgis.MessageLevel.Critical)

    def _on_fit_picked(self, action: QAction) -> None:
        """The Fit button repeats whichever fit was picked last."""
        try:
            self.fit_button.setDefaultAction(action)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not change the Fit button: {exc}", Qgis.MessageLevel.Critical)

    def _on_slice_band_toggled(self, checked: bool) -> None:
        try:
            profile_settings().setValue(SLICE_BAND_KEY, bool(checked))
            if checked:
                self._push_slice_band()
            else:
                self.view.clear_slice_band()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not show or hide the slice band: {exc}", Qgis.MessageLevel.Critical)

    def current_radargram(self) -> Radargram | None:
        self._row_view_is_bypass = False
        if self._key is None:
            return None
        # Finding 4 (M7 final review): while previewing, `self._key` is the
        # previewed line, not the working one -- and a preview must not
        # persist an empty StepStack for a line the user only hovered
        # (spec §3.3). insert=False builds and returns the same usable
        # stack (source attached) without keeping it; see stack_for's own
        # docstring and SiteSession.set_profiles, which needs the same
        # treatment for the same reason.
        stack: StepStack = self.session.stack_for(self._key, insert=self._preview_key is None)
        if stack.source is None:
            return None
        declined: str | None = None
        if self._effective_difference_index >= 0:
            self._follow_differenced_step(stack)
            # Its own `try`, and a declined difference falls through to the
            # ordinary view below rather than returning None. Returning None
            # left whatever was on screen: another step's difference, with
            # the button already off, or the cutoff's bypass with its line
            # taken down. Nothing re-renders afterwards either, because
            # `difference_cleared`'s echo reaches `set_difference_index(-1)`
            # with the index already -1 and stops at its early-out.
            try:
                return stack.difference(self._effective_difference_index)
            except ValueError as exc:
                # The differenced step changes the sample count
                # (StepStack.difference's own guard) -- already a
                # human-facing message, unlike the IndexError sibling below.
                declined = str(exc)
                self._decline_difference(declined)
            except IndexError:
                # The differenced index no longer exists at all --
                # StepStack.difference/intermediate both raise a developer-
                # facing IndexError for an out-of-range index (stack.py: "step
                # index 1 out of range (0..0)"), which is exactly what
                # applying a shorter preset, or removing the differenced
                # step, produces. Left uncaught here, it escaped into the
                # render slots' broad `except Exception`: logged Critical,
                # the image frozen on the stale render, `diff_button` still
                # checked, and `difference_label` still naming a step that no
                # longer exists -- no visible crash, just silently wrong. Its
                # own text is not shown to the user (unlike the ValueError
                # above): 0-based indices and a raw range are implementation
                # detail, not something a message bar should say.
                self._decline_difference("the differenced step no longer exists in this stack")
        try:
            row = self._handle_row()
            if row >= 0:
                spec = self._handle_spec_at(row)
                if spec is not None and spec.kind == "row":
                    # Every step but Time zero, on the line's clock (spec
                    # §4.14 Q3), and the time cutoffs after it (Q5): the
                    # processed look, to full depth. Falls back to what Time
                    # zero receives (§4.11) where the bypass can't be drawn.
                    cut_rows = [
                        i
                        for i, (step, enabled) in enumerate(stack.entries)
                        if i > row
                        and enabled
                        and (cut := handle_spec(step)) is not None
                        and cut.kind == "time"
                    ]
                    received = stack.source if row == 0 else stack.intermediate(row - 1)
                    try:
                        line_zero = stack.zero_ns()
                    except ValueError:
                        # This very step refuses (a sample past the record's
                        # end): the input, on its own clock, is what the user
                        # needs in order to fix the row.
                        return received
                    try:
                        bypass = stack.result_bypassing(row, *cut_rows)
                    except ValueError:
                        # A later step refuses the uncropped record
                        # (migrate_fk does): no error, the input view.
                        return relabel_onto(received, line_zero)
                    if not math.isclose(bypass.dt_ns, received.dt_ns, rel_tol=1e-6) or abs(
                        (bypass.t0_ns + bypass.zero_ns) - (received.t0_ns + received.zero_ns)
                    ) > 1e-6 * float(received.dt_ns):
                        # The bypass's first row is at another radar-clock
                        # time (a later Time zero crops the top): the line's
                        # row would mean something else. A shorter bypass
                        # is drawn if one arises (a cutoff no longer causes
                        # it, Q5): snap_row clamps the drag to the drawn rows.
                        return relabel_onto(received, line_zero)
                    self._row_view_is_bypass = True
                    return relabel_onto(bypass, line_zero)
                return stack.result_bypassing(row)
            return stack.result()
        except ValueError as exc:
            # A bad step (a bandpass past Nyquist, say): reported, and the
            # previous render stays on screen. A step that fails upstream of
            # a difference fails that difference first, with this same
            # message, which the decline above has already shown.
            if str(exc) != declined:
                self.error.emit(str(exc))
            return None

    def _follow_differenced_step(self, stack: StepStack) -> None:
        """Keep the Difference view on the step object it was set on when a
        move re-indexes it. Found elsewhere by identity: the index follows.
        Not found (edited in place, or removed): the index stands, and the
        object tracked becomes whatever sits there now (None when out of
        range), so today's decline paths are unchanged."""
        entries = stack.entries
        idx = self._difference_index
        tracked = self._difference_step
        if tracked is None or (idx < len(entries) and entries[idx][0] is tracked):
            self._difference_step = entries[idx][0] if idx < len(entries) else None
            return
        for j, (step, _on) in enumerate(entries):
            if step is tracked:
                self._difference_index = j
                return
        self._difference_step = entries[idx][0] if idx < len(entries) else None

    def _decline_difference(self, message: str) -> None:
        """Report `message` and revert an active difference view: shared
        by both except branches of `current_radargram`'s difference `try`
        above, so the reset-clear-emit sequence -- and the
        `difference_cleared` guard that keeps it a no-op when no
        difference was showing -- cannot drift between them."""
        self.error.emit(message)
        if self._difference_index >= 0:
            self._difference_index = -1
            self._difference_step = None
            self.difference_label.setText("")
            self.difference_cleared.emit()

    def _render(self) -> None:
        if self._key is not None and is_cut_key(self._key):
            self._draw_cut()  # a section has no stack: only the display changes
            return
        if self._key is not None and self._every_trace_trimmed(self._key):
            self._show_all_trimmed(self._key)
            return
        rg = self.current_radargram()
        if rg is None:
            self.view.set_cutoff(None)
            self._cutoff_step = None
            return
        line = None if self._key is None else self.session.line_for_key(self._key)
        self._sync_spectrum_state()
        spectrum = self.spectrum_active
        # `_shown_radargram` stays COMPACTED (`_trace_box` maps through its trace_index); only
        # the picture and the axes see the full width, with a NaN column per trimmed trace.
        # Spectrum (#34) draws the record's spectra instead, as rows of frequency bins; the
        # shown radargram stays the time record, which every time overlay reads.
        drawn = spectrum_rows(rg) if spectrum else rg
        self._open_top = open_extent_mhz(drawn.data, drawn.dt_ns) if spectrum else None
        if line is not None and drawn.trace_index is not None:
            drawn = drawn.expanded(line.n_traces)
        distance = None
        if line is not None and drawn.n_traces == line.n_traces:
            distance = self._safe_distance(line)
        self._shown_radargram = rg
        self._set_axes_holding(
            self._key or "",
            drawn.n_traces,
            drawn.n_samples,
            drawn.t0_ns,
            drawn.dt_ns,
            distance,
            zero_ns=drawn.zero_ns,
            open_top=self._open_top,
        )
        self.view.set_trimmed([] if line is None else [(t.first, t.last) for t in line.trims])
        if spectrum:
            assert self._key is not None
            stack = self.session.stack_for(self._key, insert=self._preview_key is None)
            self.image = SpectrumImage(
                drawn,
                float(self.spectrum_range_slider.value()),
                self.spectrum_colormap_combo.currentText(),
            )
            self.view.set_spectrum(drawn.data)
            self.view.set_band_lines(band_lines(stack))
        else:
            reference = self._scale_reference(rg)
            self.image = (
                self.image.with_radargram(drawn, reference)
                if isinstance(self.image, RadargramImage)
                else RadargramImage(drawn, self.percentile, self.colormap_name, reference=reference)
            )
        self.view.set_image(self.image.image)
        step_text = ""
        if self._effective_difference_index >= 0 and self._key is not None:
            entries = self.session.stack_for(self._key).entries
            step_text = f"Difference: {entries[self._effective_difference_index][0].title}"
        self.difference_label.setText(step_text)
        self._sync_strip_mapping()
        self._show_cutoff()
        self._update_velocity_fit()
        self._refresh_picks()
        self._push_slice_band()
        self._push_headroom()
        self._frame_review()
        self._sync_true_scale_button()

    def _every_trace_trimmed(self, key: str) -> bool:
        if is_cut_key(key) or not self.session.is_open:
            return False
        line = self.session.line_for_key(key)
        return bool(line.trims) and line.kept_index().size == 0

    def _show_all_trimmed(self, key: str) -> None:
        """A line whose every trace is trimmed has no record to draw: say so. The last
        picture goes too, so a display change (`_display_changed`) has nothing to draw over
        the message, and the gain strip loses its band (`_push_headroom` with no image)."""
        self._take_down_picture(key, self.session.line_for_key(key))
        self.image = None
        self.gain_strip.set_headroom(None)
        self.view.set_message(ALL_TRIMMED_TEXT)
        self.difference_label.setText("")
        self._refresh_picks()

    def shown_zero_ns(self) -> float:
        """The radar-clock time the drawn radargram's axis calls 0 (0.0 when
        nothing is drawn)."""
        rg = self._shown_radargram
        return 0.0 if rg is None else rg.zero_ns

    def step_input_zero_ns(self, row: int) -> float:
        """The `zero_ns` of what the working stack's step at `row` receives:
        the step before it, or the source for row 0. 0.0 with no source or
        when the stack cannot evaluate."""
        if self._working_key is None or not self.session.is_open:
            return 0.0
        stack = self.session.stack_for(self._working_key, insert=False)
        try:
            if row == 0:
                src = stack.source
                return 0.0 if src is None else src.zero_ns
            return stack.intermediate(row - 1).zero_ns
        except ValueError:
            return 0.0

    def _scale_reference(self, shown: Radargram) -> Radargram:
        """The radargram the display limit is taken from: `shown` itself
        for a difference view or a row handle's fallback input view (each is
        its own scale), else the displayed stack with every enabled gain-curve step
        bypassed, and the Time zero row too while its bypass is drawn (a row
        handle's fallback input view is its own scale). Never bypasses the
        time cutoff -- see the module docstring. Called after
        `current_radargram`, so a declined difference has already reset
        `_effective_difference_index`."""
        if self._effective_difference_index >= 0 or self._key is None:
            return shown
        handle_row = self._handle_row()
        if handle_row >= 0 and self._handle_spec_is_row(handle_row):
            if not self._row_view_is_bypass:
                return shown  # the fallback: the record Time zero receives
        else:
            handle_row = -1
        try:
            stack = self.session.stack_for(self._key, insert=self._preview_key is None)
            rows = {
                i
                for i, (step, enabled) in enumerate(stack.entries)
                if enabled and curve_param_name(step) is not None
            }
            if handle_row >= 0:
                rows.add(handle_row)  # the bypassed Time zero (§4.14 Q3)
            return stack.result_bypassing(*rows)
        except ValueError as exc:
            _log(f"could not measure the display scale without the gain curves: {exc}")
            return shown

    def _handle_row(self, row: int | None = None) -> int:
        """`row` (default: the selected one) when it is a handle row (a cutoff, or Time zero in
        sample mode), else -1. Resolved against the live working stack on every call, never
        cached: see the module docstring."""
        row = self._selected_row if row is None else row
        if self._preview_key is not None or self._working_key is None or row < 0:
            return -1
        if is_cut_key(self._working_key):  # a cut has no stack, so no cutoff
            return -1
        # `close_site` drops the site before it emits `line_opened("")`, so
        # a slot that runs before this dock's own `_open` (the Processing
        # panel's `step_selected(-1)`, when that panel was built first) can
        # still see the old working key here.
        if not self.session.is_open:
            return -1
        entries = self.session.stack_for(self._working_key, insert=False).entries
        if row >= len(entries) or handle_spec(entries[row][0]) is None:
            return -1
        return row

    def _handle_spec_at(self, row: int) -> ParamSpec | None:
        """The handle parameter of the working stack's step at `row`, None
        when `row` is no handle row or nothing is open."""
        if self._working_key is None or not self.session.is_open:
            return None
        entries = self.session.stack_for(self._working_key, insert=False).entries
        return handle_spec(entries[row][0]) if 0 <= row < len(entries) else None

    def _handle_spec_is_row(self, row: int) -> bool:
        """Whether the handle at `row` is a `row` kind: the profile then
        draws the bypass, or the step's input (see `current_radargram`)."""
        spec = self._handle_spec_at(row)
        return spec is not None and spec.kind == "row"

    def _show_cutoff(self) -> None:
        row = self._handle_row()
        if row < 0 or self._working_key is None:
            self._cutoff_step = None
            self.view.set_cutoff(None)
            return
        step = self.session.stack_for(self._working_key, insert=False).entries[row][0]
        spec = self._handle_spec_at(row)
        assert spec is not None
        if spec.kind == "row":
            # Time zero's first kept row, on the record `current_radargram`
            # drew (the bypass, or its input in the fallback), on the line's clock.
            shown = self._shown_radargram
            if shown is None or self._effective_difference_index >= 0:
                # A difference view draws another record, whose rows are not
                # the step's: no line to drag there.
                self._cutoff_step = None
                self.view.set_cutoff(None)
                return
            self._cutoff_step = step
            self.view.set_cutoff(
                float(shown.t0_ns + int(step.params[str(spec.name)]) * shown.dt_ns), kind="start"
            )
            return
        name = str(spec.name)
        self._cutoff_step = step
        self.view.set_cutoff(
            float(
                retime_ns(
                    float(step.params[name]), self.step_input_zero_ns(row), self.shown_zero_ns()
                )
            )
        )

    def set_selected_step(self, row: int) -> None:
        """`ProcessingDock.step_selected`: remember the row, and re-render
        when it is, or was, a cutoff row (the image and the line both
        depend on it). A stack edit re-renders through `_on_stack_changed`
        already, and the `step_selected` echo of a drag arrives with the
        row unchanged, so neither renders a second time here."""
        try:
            if row == self._selected_row:
                return
            was = self._handle_row() >= 0
            self._selected_row = row
            if was or self._handle_row() >= 0:
                self._render()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not follow the selected step: {exc}", Qgis.MessageLevel.Critical)

    def _on_cutoff_dragged(self, end_ns: float) -> None:
        try:
            row = self._handle_row()
            key = self._working_key
            if row < 0 or key is None:
                return
            step = self.session.stack_for(key, insert=False).entries[row][0]
            # The identity check `gain_curve_link.py`'s `on_gain_points` makes: the
            # line was drawn from `_cutoff_step`, and a drag released over
            # some other step must not write onto it.
            if step is not self._cutoff_step:
                return
            spec = handle_spec(step)
            if spec is not None and spec.kind == "row":
                self._write_row_handle(key, row, step, spec, end_ns)
                return
            if spec is None or spec.kind != "time":
                return
            name = str(spec.name)
            shown, input_zero = self.shown_zero_ns(), self.step_input_zero_ns(row)
            drawn = float(retime_ns(float(step.params[name]), input_zero, shown))
            if end_ns == drawn:
                return  # an unmoved handle writes nothing, on any clock
            value = float(retime_ns(end_ns, shown, input_zero))
            if value == step.params[name]:
                return
            try:
                new = build_step(step.name, **{**step.params, name: value})
            except ValueError as exc:
                self.error.emit(str(exc))
                return
            # Recorded before replace_step, as `on_gain_points` does: the
            # re-render it triggers reads this very object back.
            self._cutoff_step = new
            self.session.replace_step(key, row, new)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not move the time cutoff: {exc}", Qgis.MessageLevel.Critical)

    def _write_row_handle(
        self, key: str, row: int, step: Any, spec: ParamSpec, t_ns: float
    ) -> None:
        """A drag of Time zero's line released at `t_ns` on the shown clock:
        the row it sits on, written when it is not the row already there."""
        shown = self._shown_radargram
        if shown is None or not shown.dt_ns:
            return
        name = str(spec.name)
        value = round((t_ns - shown.t0_ns) / shown.dt_ns)
        if value == step.params[name]:
            return  # an unmoved handle writes nothing
        try:
            new = build_step(step.name, **{**step.params, name: int(value)})
        except ValueError as exc:
            self.error.emit(str(exc))
            return
        self._cutoff_step = new
        self.session.replace_step(key, row, new)

    def _sync_strip_mapping(self) -> None:
        if self.view.transform is not None:
            self.gain_strip.set_time_mapping(self.view.transform, MARGIN_TOP)

    def show_gain_strip(
        self,
        points: list[list[float]] | None,
        owner: Any = None,
        input_zero_ns: float | None = None,
    ) -> None:
        """Show the strip editing `points`, or hide it (`points is None`, the
        selected step is not a curve, or nothing has rendered yet so there
        is no axis to share).

        `owner` says whose curve `points` is and goes straight through to
        `GainStrip.set_points`, which needs it to tell an echo of the
        strip's own edit (refused mid-drag) from a payload belonging to a
        different curve (the gesture ends and the payload is accepted) --
        see the gain strip module docstring's fourth invariant. It is
        defaulted here, unlike on `set_points` itself, only so the three
        hide calls need not invent a token for a payload that is never
        delivered -- the `points is None` branch returns without reaching
        `set_points` at all. A `None` owner alongside real points is
        honoured as a different owner only when the strip shows a real one
        (it then ends any gesture in progress); callers always pass a real
        token.

        While a preview is up this is deferred rather than acted on: the
        strip edits a step in the WORKING line's stack and writes on
        drag, so a strip whose curve belongs to a line that is not on
        screen is precisely the C2 configuration (spec §3.3). Deferred
        rather than dropped, because the request can carry a NEW curve
        (the working line finishing a load mid-preview) that
        `_exit_preview` must still honour once the preview ends, rather
        than re-showing whatever was on screen before it started.

        `input_zero_ns` says which clock `points` are on: the `zero_ns` of
        what the curve step receives. They are moved onto the shown clock
        at the moment they are drawn (so a payload deferred through a
        preview lands on the working line's clock, not the preview's).
        None means `points` are already on the shown clock.

        While Spectrum is active the strip stays hidden (its curve is in time), and the
        latest request is replayed when Spectrum goes off.
        """
        self._strip_request = (points, owner, input_zero_ns)
        if self.spectrum_active:
            self.gain_strip.hide()
            return
        if self._preview_key is not None:
            self._deferred_strip = None if points is None else (points, owner, input_zero_ns)
            if points is None:
                # An explicit "hide" that arrives mid-preview is still an
                # instruction: without this, _exit_preview's
                # _strip_was_visible branch re-shows the previous curve for
                # a step that is no longer selected.
                self._strip_was_visible = False
            self.gain_strip.hide()
            return
        if points is None or self.view.transform is None:
            self.gain_strip.hide()
            return
        self._sync_strip_mapping()
        if input_zero_ns is not None:
            shown = self.shown_zero_ns()
            points = [[float(retime_ns(float(t), input_zero_ns, shown)), g] for t, g in points]
        self.gain_strip.set_points(points, owner)
        self.gain_strip.show()
        self._push_headroom()

    def _push_headroom(self) -> None:
        """Give the strip the displayed line's envelope and the display
        limit, or take them away (a difference view has no limit that means
        anything beside a gain curve). Nothing to do while the strip is
        hidden: `show_gain_strip` pushes when it is shown. With no image
        the band is cleared, not left as the previous line's. The envelope is
        recomputed here and on a display change only, never on a cursor
        move (spec §5)."""
        if self.gain_strip.isHidden():
            return
        if self.image is None:
            self.gain_strip.set_headroom(None)  # never the previous line's band
            return
        try:
            if self._effective_difference_index >= 0:
                self.gain_strip.set_headroom(None)
                return
            rg = self.image.rg
            unipolar = (
                self._key is not None
                and self.session.stack_for(
                    self._key, insert=self._preview_key is None
                ).output_unipolar
            )
            self.gain_strip.set_headroom(
                Headroom(
                    limit=self.image.limit,
                    t0_ns=rg.t0_ns,
                    dt_ns=rg.dt_ns,
                    envelope=row_envelope(rg.data, self.percentile),
                    one_sided=bool(unipolar),
                )
            )
            self._push_trace()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the gain strip's headroom: {exc}", Qgis.MessageLevel.Warning)

    def _push_trace(self) -> None:
        """The trace under the session cursor, for the strip's dark line."""
        if self.image is None or self.gain_strip.headroom is None:
            self.gain_strip.set_trace(None)
            return
        rg = self.image.rg
        c = self.session.current_trace
        self.gain_strip.set_trace(rg.data[:, c] if 0 <= c < rg.n_traces else None)

    def _refresh_velocity(self, *_: Any) -> None:
        # I4: both halves of this guard matter, even though only the first
        # is reachable today. `self._key is None` alone would not be
        # enough: `resolved_velocity` -> `line_for_key` -> `_require_site()`
        # raises `ProjectError` (not a `KeyError`) once the site is closed,
        # which the broad `except Exception` below would then catch and
        # log as a Critical failure instead of this returning quietly --
        # a silent no-op and a logged error are not the same outcome, so
        # this is not redundant with the exception handler even though
        # nothing in today's call graph reaches it (`close_site` always
        # emits `line_opened("")` -- which clears `self._key` via `_open`
        # -- before `site_closed`). Keep both halves.
        if self._key is not None and self.session.is_open:
            try:
                model: VelocityModel = self.session.resolved_velocity(self._key)
                label = (
                    "cut velocity"
                    if is_cut_key(self._key)
                    else velocity_source(self.session, self._key)
                )
                self.view.set_velocity(model)
                self._velocity_value = velocity_text(
                    model.surface_velocity, self._velocity_quantity
                )
                self._velocity_source = label
                # A cut has no spectrum of its own to measure: no wavelength.
                self._velocity_m_ns = None if is_cut_key(self._key) else model.surface_velocity
                self._refresh_wavelength()
            except KeyError:
                # No velocity on the grid and no line to take one from: the
                # old depth axis must not stay on screen (#14).
                self.view.set_velocity(None)
                self._forget_velocity()
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                self.view.set_velocity(None)
                self._forget_velocity()
                _log(f"could not resolve the line's velocity: {exc}", Qgis.MessageLevel.Critical)
        # Every path, the early ones included, resets the strip: a line that
        # just went away must not leave the old read-out and buttons behind.
        self._update_velocity_fit()
        self._sync_true_scale_button()

    def _forget_velocity(self) -> None:
        """No velocity to show, so no wavelength either, now or on a later
        stack change."""
        self._velocity_value = ""
        self._velocity_source = ""
        self._velocity_m_ns = None
        self._show_velocity_text("")

    def _configure_channels(self, n: int) -> None:
        self.channel_combo.blockSignals(True)
        self.channel_combo.clear()
        for i in range(n):
            self.channel_combo.addItem(f"channel {i}", i)
        if self._key is not None:
            self.channel_combo.setCurrentIndex(self.session.channel(self._key))
        self.channel_combo.blockSignals(False)
        self.channel_combo.setVisible(n > 1)

    def _channel_changed(self, index: int) -> None:
        if self._preview_key is not None:
            # Spec §3.3: a preview is never a write target. Unlike
            # set_trace/set_selection, session.set_channel has no
            # current_key guard of its own, so this is the only thing
            # standing between a hovered line and a permanent change to
            # which channel it renders. The combo is also disabled while
            # previewing (see `_enter_preview`) so this is a second line
            # of defence, not the only one -- the same shape as every
            # other guard in this file.
            return
        if self._key is None or index < 0:
            return
        try:
            self.session.set_channel(self._key, index)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not switch channel: {exc}", Qgis.MessageLevel.Critical)

    # ---- viewer events -----------------------------------------------------
    def _hovered(self, trace: int) -> None:
        if self._key is None:
            return
        try:
            self.session.set_trace(self._key, trace)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the hovered trace: {exc}", Qgis.MessageLevel.Critical)

    def _range_selected(self, a: int, b: int) -> None:
        if self._key is None:
            return
        try:
            self.session.set_selection(self._key, a, b)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the selection: {exc}", Qgis.MessageLevel.Critical)

    def _selection_cleared(self) -> None:
        # Spec §3.3: a preview is never a write target. `_hovered` and
        # `_range_selected` above reach the session with `self._key` --
        # the DISPLAYED key, preview or working -- and let the session's
        # own `current_key` check structurally no-op a write that arrives
        # while a preview is up. `SiteSession.clear_selection()` cannot be
        # routed the same way: it takes no key argument at all, and
        # unconditionally clears whichever line IS `current_key` -- so
        # calling it while previewing would not be rejected, it would
        # reach past the previewed line and clear the WORKING line's real
        # selection from a click the user only meant for the line they
        # were glancing at. Guarded explicitly instead, the same way
        # `_channel_changed` already guards `session.set_channel` (which
        # has the identical gap for the identical reason).
        if self._preview_key is not None or self._working_key is None:
            return
        try:
            self.session.clear_selection()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not clear the selection: {exc}", Qgis.MessageLevel.Critical)

    def _on_pick_delete_requested(self, index: int) -> None:
        """Relay a right-click on a pick as its key and row id (#36). Refused on a
        preview, with the same reason `_pick` gives: a preview never edits data, and
        `session.picks.delete_pick` refuses it independently -- this is the message."""
        try:
            if self._preview_key is not None:
                self.error.emit(
                    "picks are deleted on the working line; this is a preview — "
                    "select the line on the map to work on it"
                )
                return
            if self._key is None or not 0 <= index < len(self._pick_ids):
                _log(f"no pick at index {index} on the profile to delete")
                return
            self.pick_delete_requested.emit(self._key, self._pick_ids[index])
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not relay the pick to delete: {exc}", Qgis.MessageLevel.Critical)

    def _on_undo_key(self) -> None:
        try:
            self.pick_undo_requested.emit()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not relay the undo: {exc}", Qgis.MessageLevel.Critical)

    def _pick(self, trace: int, time_ns: float) -> None:
        if self._preview_key is not None:
            # A preview never authors data (spec §3.3, §4.3). `self._key`
            # is the DISPLAYED line, so without this a shift-click on a
            # previewed radargram would emit a pick for a line the user
            # only hovered.
            #
            # M8: this used to return silently, which was right while
            # nothing consumed `pick_requested` -- there was no pick to
            # miss. Now there is, and silence is indistinguishable from a
            # pick that worked: the user shift-clicks a previewed line
            # and nothing whatever happens, which is the same complaint
            # issue #33 records about steps that "disappear". The guard
            # is unchanged; it says why now. `session.picks.add_pick` refuses
            # the same write independently -- this is the message, not
            # the protection.
            self.error.emit(
                "picks are authored on the working line; this is a preview — "
                "select the line on the map to work on it"
            )
            return
        # I6: guarded like every other slot in this file, for the reason
        # this file's own docstring states -- not because there is
        # nothing downstream: `pick_requested` IS connected now, to
        # `plugin_parts/profile_picks.py`'s `on_pick_requested`, which relays into
        # `session.picks.add_pick` and reports a failure on the message bar,
        # and `set_pick_mode` has a real control wired to it, the Pick
        # toolbar toggle (`plugin.py`'s `_toggle_pick_mode`). Picks are
        # authored by clicking (Pick mode on) or Shift-clicking (off) the
        # profile; hand-editing the `picks` layer on the map canvas with
        # QGIS's own tools still works (the layer stays writable on
        # purpose) but is no longer the only way in.
        #
        # Verified directly: an exception raised by a *downstream*
        # subscriber of `pick_requested` is swallowed by PyQt at the
        # point that subscriber is invoked, and never propagates back
        # into this `try` at all -- so this cannot catch that relay's own
        # bug, or `session.picks.add_pick`'s. What it does guard is this
        # method's own body, which is exactly the "every slot guards its
        # body" rule this file's docstring states, and the one place
        # that will matter if this method ever grows logic ahead of the
        # `emit()` call. A pick is authored data with no other source of
        # truth; failing loudly here is cheap insurance for what this
        # line can control.
        if self._key is None:
            return
        try:
            self.pick_requested.emit(self._key, trace, time_ns)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not relay the pick: {exc}", Qgis.MessageLevel.Critical)
