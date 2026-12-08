"""Trace a diffraction hyperbola from a box, as dots on its outer edge.

The author draws a box around a hyperbola. This module finds the strongest
hyperbola t(x) = sqrt(t0^2 + 4 (x - x0)^2 / v^2) inside it, marks the outer
edge of its top band on each trace, throws away the edges that disagree, and
thins the rest to about ten dots. The dots are ordinary picks: the caller fits
them with ``fit_hyperbola`` exactly as it fits clicked points.

The scan scores a curve by stacking the signed amplitudes along it, after
taking each row's mean across the box away. A curve that follows one lobe of
the band adds up; one that cuts across the band's lobes, or runs along a flat
layer, cancels. Scoring |amplitude| instead (blind to phase) let a steep curve
sit in the bright apex and win on real lines (#140).

The edge is the zero crossing into the band's first strong lobe (spec §4.2,
the author's ruling after the real-data check). A faint precursor lobe runs
ahead of the band the author sees; the first version marked where the signal
first reached a fifth of its peak, which often fell on that precursor, so the
traced curve floated above the hyperbola. The lobe is chosen once per box,
from the stack along the scan's curve of the traces near its apex, so every
trace follows the same one, and the same one however much of the legs the box
holds. A zero crossing does not depend on how bright the trace is, so the edge
does not drift deeper as a leg fades.

Every dot stays on that lobe: the crossing is locked to it (spec §4.2). On
each trace it is looked for only in a narrow window around where the lobe is
expected, the scan's curve plus the lobe's offset on the stack. A trace with
no crossing there gives no dot; the tracer never takes the next lobe up or
down. A window that reached further below the expected crossing than above it
took the next lobe down wherever a leg's crossing came early, and dots on a
leg jumped down a level; a window a quarter period wide either way followed
the layers a faded leg runs into, and the dots floated off the band (#140).

Before the dots are returned they are fitted exactly as the panel will fit
them, and refused when that fit cannot be trusted (spec §4.3 step 4): when its
apex lies outside the dots, they follow a dipping reflector or some other
feature, not a hyperbola with its apex in the box; when they are too flat,
their curvature lies inside the window that holds them to the lobe and the
fit's sigma is far too small.

A box whose top lies in the direct wave, within ``_DIRECT_WAVE_PERIODS`` of
0 ns, holds its ringing, and the ringing rules the box: its period, the
scan's curve (broad and nearly flat) and the lobe the dots follow (#297).
There, a trace that fails, or whose fit is faster than real ground, is
refused with one reason: the box's top is inside the direct wave; click
the points by hand, or draw the top lower if the apex is below it. A box
below it is traced as before, and so is one there whose trace holds. 0 ns
is the line's own zero: the Time zero step's when the stack has one, else
the header's, which on the lines measured lies within 0.7 ns of the direct
wave's first break.

This is not the Time zero step's default rule (0.2 of the direct wave's
peak). Its ``zero_crossing`` mode reads this same edge on the direct wave
(#210), with the lobe rule both share in ``nsgeo._lobes``. ``trace_hyperbola``
takes no Time zero fraction.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from nsgeo._lobes import _dominant_period_ns, _first_strong_lobe, _zero_at
from nsgeo.velocity_fit import HyperbolaFit, fit_hyperbola, hyperbola_time

__all__ = [
    "MAX_BOX_CELLS",
    "MAX_DOTS",
    "MIN_DOTS",
    "TraceBox",
    "V_MAX_M_NS",
    "V_MIN_M_NS",
    "trace_hyperbola",
]

MAX_DOTS = 10
MIN_DOTS = 4
V_MIN_M_NS = 0.03
V_MAX_M_NS = 0.30
#: Traces times samples a box may hold. Read at call time (tests change it).
#: Measured on a real line: a box of 196 000 cells (960 traces by 204 samples)
#: traces in about 0.5 s (0.46-0.51 s over ten runs); the largest box drawn
#: around a saved hand fit (a 75% margin), in 0.24 s.
MAX_BOX_CELLS = 200_000

_MIN_BOX = 8  # traces and samples
#: The best curve's stack must stand this many noise deviations above zero, or
#: the box holds nothing but noise and clutter. Noise alone tops out near 4.8
#: (120 planted boxes); the author's real hyperbolas score 9 to 60.
_DETECT_Z = 6.0
#: The scan's grid: apex times at most this many periods apart, this many
#: velocities, and at most this many traces read in the coarse round.
_T_STEP_PERIODS = 1.0 / 8.0
_N_VELOCITIES = 28
_COARSE_TRACES = 96
#: The coarse round's apex positions lie at most this many traces apart, with
#: at least ``_COARSE_APEXES`` and at most ``_COARSE_APEXES_MAX`` of them. A
#: plain planted hyperbola (15 ns, 0.07 m/ns) whose legs fill a wide box is
#: found from every apex position against the grid with 8 traces between
#: apexes, and missed from some at 8.7 (24 apexes over a 201-trace box): the
#: curve nearest it scores below one off the hyperbola, and refining cannot
#: walk that far back. 4 leaves twice the margin. The cap keeps a wide box
#: quick, so past about 253 traces the apexes are again more than 8 apart and
#: some plain hyperbolas are refused ("too flat"), never given a wrong velocity.
_COARSE_APEX_TRACES = 4
_COARSE_APEXES = 24
_COARSE_APEXES_MAX = 64
#: With more apexes the coarse round reads fewer traces, down to this many, so
#: its cost stays near that of ``_COARSE_APEXES`` apexes on
#: ``_COARSE_TRACES`` traces.
_COARSE_TRACES_MIN = 48
#: "Strong" is judged on the stack of only the traces where the scan's curve
#: lies within this many periods of its apex time (at least ``_MIN_BOX`` of
#: them). Stacked over the whole box, the bigger the box the more of the legs
#: it held, where the lobe ahead grows against the band (0.25 of the peak at
#: the apex, 0.51 at the last clicked dot): on the author's lines a box 1.4-2.5
#: times the hyperbola's extent took the lobe ahead and moved v by 8-13% (#140).
#: Over boxes of margins 10-75% around their hand fits, 0.25 chooses the same
#: lobe on every box of every fit whose scan takes the hyperbola; the whole
#: box put 12 boxes a lobe off their 20% box, 0.5 four (0.46-0.53 at the apex).
_APEX_STACK_PERIODS = 0.25
#: Each trace's crossing is looked for only this many periods either side of
#: where the lobe is expected. Near the apex of the author's hand fits, where
#: the band is clearest, the crossing lies within 0.097 periods of that on 80%
#: of traces, 0.124 on 90% and 0.150 on 95%; on the legs beyond the last
#: clicked dot, half the traces are further off than 0.175. A half-width of
#: 0.125 still lets 90% of the legs reach 90% of the clicked extent (0.1 and
#: 0.075: 87%).
_LOBE_WINDOW_PERIODS = 0.125
#: No dot lies further than this many periods from the fit through the dots:
#: the next crossing into a lobe of the same sign is a whole period away.
_LOBE_TOLERANCE_PERIODS = 0.25
#: A trace's lobe must peak at least this fraction of the lobe's peak on the
#: band's strongest traces. Where a leg fades below it, the leg ends. On the
#: author's hand fits, the lobe at the outermost clicked dots is 0.51 of that
#: (median; the 10th percentile is 0.18, the 25th 0.34): 0.2 keeps 86% of them,
#: 0.3 78% and 0.4 65%.
_FAINT_FRACTION = 0.2
#: Residuals beyond this many median absolute residuals are dropped.
_OUTLIER_MADS = 3.0
#: ...but never closer than this many samples, so a near-perfect fit keeps all.
_OUTLIER_FLOOR_SAMPLES = 0.5
#: The returned dots' fit is refused as no hyperbola when its apex lies more
#: than this many trace spacings (the box's median) beyond the dots. A
#: straight dipping reflector's dots put it on the fit's apex search bound, 15
#: spacings out on planted lines; a hyperbola's own dots put it inside them,
#: or 1-2 spacings out when the box's side cuts just past the apex. On the
#: author's hand fits it lies inside the dots on every box that traced the
#: hyperbola they clicked, and 14 and 24 spacings out on the two that traced
#: another feature.
_APEX_OUTSIDE_SPACINGS = 3.0
#: The returned dots' fit is refused as too flat when its moveout, from the
#: apex to the farthest dot, is under this many periods: about twice the lobe
#: window's full width. On 2176 tight boxes over planted hyperbolas among
#: layers, 88-95% of the fits below it are off by over 3 sigma and 5%, 64%
#: from 0.45 to 0.48 and 37-46% from 0.48 to 0.55; a higher bar refuses about
#: as many right fits as wrong ones. On the author's hand fits, every box that
#: traced the hyperbola they clicked has 0.54 or more; the two below it that
#: traced that hyperbola (0.07 and 0.20) gave 0.7 and 1.3 times what the
#: other boxes around it gave.
_MIN_MOVEOUT_PERIODS = 0.45
#: The box's top lies in the direct wave when it is less than this many of the
#: box's dominant periods below 0 ns. Measured on 205 boxes (the hand-fit
#: test's five) around 41 hand fits on three sites: no width from 1.0 to 2.5
#: refuses a box that traces well, since the rule refuses only a trace that
#: fails or is flat; the width decides which failing boxes are given this
#: reason. 1.25-1.5 gives it to the boxes whose hand apex lies in the ringing
#: (and one whose top reaches a native 350 MHz line's 5 ns direct wave); 2.0
#: also to eight around apexes 2.5-3 periods down, where it is false.
_DIRECT_WAVE_PERIODS = 1.5
#: A trace in the direct wave faster than this (m/ns) is the ringing's broad
#: curve, not a hyperbola. On those boxes every trace that agreed with its
#: hand fit is 0.166 m/ns or slower, and the wrong ones in the direct wave
#: 0.228 or faster (and one at 0.163, which no bar can part from a good one).
#: No ground is this fast; an antenna separation reads a shallow fit up to
#: about 28% fast.
_DIRECT_WAVE_V_MAX_M_NS = 0.2
#: Said of the box, not the apex: a tall box whose top reaches 0 ns around a
#: deeper hyperbola gets it too, and is traced once its top is drawn lower.
_IN_DIRECT_WAVE = (
    "The box's top is inside the direct wave near time zero, where the tracer cannot "
    "follow a hyperbola. If the apex is inside it too, click its points by hand; if the "
    "apex is lower, draw the box's top below the direct wave."
)
_TOO_FLAT = (
    "The traced points are too flat to give a velocity: draw the box further down "
    "the hyperbola's legs."
)


@dataclass(frozen=True)
class TraceBox:
    first_trace: int  # inclusive; any order in, normalised by trace_hyperbola
    last_trace: int
    top_ns: float  # on the same clock as `times_ns`
    bottom_ns: float


def _too_few(n: int) -> str:
    return f"Too few points were left after cleaning ({n}); a fit needs at least {MIN_DOTS}."


def _too_faint() -> ValueError:
    return ValueError("The hyperbola in the box is too faint to trace.")


def _check_trust(
    x_m: np.ndarray, t_ns: np.ndarray, spacing_m: float, period_ns: float
) -> HyperbolaFit:
    """Fit the dots about to be returned exactly as the panel will, the first
    as the apex guess, and refuse when that fit cannot be trusted (spec §4.3
    step 4). Any ``fit_hyperbola`` refusal passes through unchanged. Returns
    the fit."""
    fit = fit_hyperbola(x_m, t_ns, float(x_m[0]))
    beyond = max(float(x_m.min()) - fit.apex_x_m, fit.apex_x_m - float(x_m.max()), 0.0)
    if beyond > _APEX_OUTSIDE_SPACINGS * spacing_m:
        raise ValueError("No hyperbola was found in the box.")
    far = x_m[int(np.argmax(np.abs(x_m - fit.apex_x_m)))]
    if float(hyperbola_time(fit, far)) - fit.t0_ns < _MIN_MOVEOUT_PERIODS * period_ns:
        raise ValueError(_TOO_FLAT)
    return fit


def _crossings(seg: np.ndarray, times: np.ndarray, sign: float) -> tuple[np.ndarray, np.ndarray]:
    """(times, peaks): each zero crossing into a lobe of ``sign`` in one
    trace's samples, and the peak of the lobe it starts (as a positive
    number)."""
    s = sign * np.asarray(seg, dtype=float)
    starts = np.flatnonzero((s[:-1] <= 0.0) & (s[1:] > 0.0)) + 1
    ends = np.flatnonzero((s[:-1] > 0.0) & (s[1:] <= 0.0)) + 1
    found_t, found_p = [], []
    for j in starts:
        stop = ends[ends > j]
        k = int(stop[0]) if stop.size else s.size
        found_t.append(_zero_at(seg, times, int(j)))
        found_p.append(float(s[j:k].max()))
    return np.array(found_t), np.array(found_p)


def _score(
    img: np.ndarray,
    x_m: np.ndarray,
    t_top: float,
    dt_ns: float,
    apex_x: np.ndarray,
    t0: np.ndarray,
    v: np.ndarray,
    min_valid: int,
) -> np.ndarray:
    """|Sum of the signed amplitudes| along each candidate curve over the
    square root of their count, over the box's traces where the curve lies
    inside the box; -1 where too few traces do.

    Divided by sqrt(count), noise scores the same whatever the curve's length,
    so a long curve and a short one compare fairly.
    """
    n_rows, n_tr = img.shape
    out = np.empty(apex_x.size)
    cols = np.arange(n_tr)[None, :]
    chunk = max(1, 2_000_000 // n_tr)
    for lo in range(0, apex_x.size, chunk):
        sl = slice(lo, lo + chunk)
        dx = x_m[None, :] - apex_x[sl, None]
        t = np.sqrt(t0[sl, None] ** 2 + 4.0 * dx**2 / v[sl, None] ** 2)
        row = (t - t_top) / dt_ns
        valid = (row >= 0.0) & (row <= n_rows - 1)
        r0 = np.clip(np.floor(row).astype(int), 0, n_rows - 2)
        w = np.clip(row - r0, 0.0, 1.0)
        val = img[r0, cols] * (1.0 - w) + img[r0 + 1, cols] * w
        count = valid.sum(axis=1)
        stack = np.abs((val * valid).sum(axis=1)) / np.sqrt(np.maximum(count, 1))
        out[sl] = np.where(count >= min_valid, stack, -1.0)
    return out


def _scan(
    img: np.ndarray,
    x_m: np.ndarray,
    t_top: float,
    t_bottom: float,
    dt_ns: float,
    period_ns: float,
) -> tuple[float, float, float, float]:
    """Best (apex x, t0, v, score), coarse to fine.

    The apex times are a fraction of a period apart, so a curve on a lobe is
    not stepped over, and the apex positions a few traces apart up to
    ``_COARSE_APEXES_MAX`` of them (about 253 traces). The coarse round reads
    an even spread of at most ``_COARSE_TRACES`` traces, fewer as the apex
    positions grow, which keeps a large box quick. Each round refines across
    one step of the round before either side, the step taken from that
    round's grid before it is clipped to the box: a clipped grid at the box's
    side has no step, and froze there.
    """
    n_tr = img.shape[1]
    min_valid = max(_MIN_BOX, n_tr // 4)
    # A line laid out against its grid runs to smaller distances: bound by
    # the box's least and greatest distance, never its first and last.
    x_lo, x_hi = float(x_m.min()), float(x_m.max())
    n_x = -(-(n_tr - 1) // _COARSE_APEX_TRACES) + 1
    n_x = min(n_tr, max(_COARSE_APEXES, min(n_x, _COARSE_APEXES_MAX)))
    xa = np.linspace(x_lo, x_hi, n_x)
    n_t = int(np.ceil((t_bottom - t_top) / (_T_STEP_PERIODS * period_ns))) + 1
    ta = np.linspace(t_top, t_bottom, max(2, min(n_t, 160)))
    va = np.geomspace(V_MIN_M_NS, V_MAX_M_NS, _N_VELOCITIES)
    n_sub = _COARSE_TRACES * _COARSE_APEXES // n_x
    n_sub = min(n_tr, max(_COARSE_TRACES_MIN, min(n_sub, _COARSE_TRACES)))
    sub = np.unique(np.linspace(0, n_tr - 1, n_sub).round().astype(int))
    step_x, step_t, ratio = xa[1] - xa[0], ta[1] - ta[0], va[1] / va[0]
    for round_no in range(4):
        mesh = np.meshgrid(xa, ta, va, indexing="ij")
        gx, gt, gv = (m.ravel() for m in mesh)
        if round_no == 0 and sub.size < n_tr:
            need = max(1, int(np.ceil(min_valid * sub.size / n_tr)))
            score = _score(img[:, sub], x_m[sub], t_top, dt_ns, gx, gt, gv, need)
        else:
            score = _score(img, x_m, t_top, dt_ns, gx, gt, gv, min_valid)
        k = int(np.argmax(score))
        best = (float(gx[k]), float(gt[k]), float(gv[k]), float(score[k]))
        if round_no == 3:
            break
        # Refine: seven points across the best, one old step either side.
        xa = np.clip(best[0] + np.linspace(-step_x, step_x, 7), x_lo, x_hi)
        ta = np.clip(best[1] + np.linspace(-step_t, step_t, 7), t_top, t_bottom)
        va = np.clip(best[2] * np.geomspace(1.0 / ratio, ratio, 7), V_MIN_M_NS, V_MAX_M_NS)
        step_x, step_t, ratio = step_x / 3.0, step_t / 3.0, ratio ** (1.0 / 3.0)
    return best


def _stack_along(
    img: np.ndarray, times: np.ndarray, curve: np.ndarray, period_ns: float
) -> tuple[np.ndarray, np.ndarray]:
    """(lags, stack): the box read along the curve, at each lag from it, and
    averaged over the traces. That keeps the hyperbola's wavelet and averages
    away what does not follow the curve. Lags no trace reaches are left out."""
    dt = float(times[1] - times[0])
    lags = np.arange(-1.5 * period_ns, 1.5 * period_ns + dt / 2.0, dt)
    total = np.zeros(lags.size)
    count = np.zeros(lags.size)
    for col in range(img.shape[1]):
        if not times[0] <= curve[col] <= times[-1]:
            continue
        t = curve[col] + lags
        inside = (t >= times[0]) & (t <= times[-1])
        total[inside] += np.interp(t[inside], times, img[:, col])
        count[inside] += 1.0
    reached = count > 0.0
    return lags[reached], total[reached] / count[reached]


def trace_hyperbola(
    data: np.ndarray,
    times_ns: np.ndarray,
    distance_m: np.ndarray,
    box: TraceBox,
    *,
    max_dots: int = MAX_DOTS,
) -> list[tuple[int, float]]:
    """Dots ``(trace, time)`` on the outer edge of the strongest hyperbola in
    ``box``, the apex-nearest first and the rest in trace order.

    The edge is the zero crossing into the band's first strong lobe, read
    between samples by linear interpolation. ``data`` is (n_samples,
    n_traces); ``times_ns`` is each row's time on the clock the fit uses;
    ``distance_m`` is each trace's distance along the line (spacing may be
    uneven). Raises ``ValueError`` with a plain reason.
    """
    data = np.asarray(data, dtype=float)
    times = np.asarray(times_ns, dtype=float)
    dist = np.asarray(distance_m, dtype=float)
    n_samples, n_traces = data.shape
    tr0 = int(np.clip(min(box.first_trace, box.last_trace), 0, n_traces - 1))
    tr1 = int(np.clip(max(box.first_trace, box.last_trace), 0, n_traces - 1))
    top, bottom = sorted((float(box.top_ns), float(box.bottom_ns)))
    rows = np.flatnonzero((times >= top) & (times <= bottom))
    n_box_tr = tr1 - tr0 + 1
    if n_box_tr < _MIN_BOX or rows.size < _MIN_BOX:
        raise ValueError(
            "The box is too small to hold a hyperbola: draw it around the apex "
            "and at least part of a leg."
        )
    if n_box_tr * rows.size > MAX_BOX_CELLS:
        raise ValueError(
            f"The box is too big to trace quickly ({n_box_tr} traces by "
            f"{bottom - top:.0f} ns). Draw it closer around one hyperbola."
        )
    r0, r1 = int(rows[0]), int(rows[-1])
    box_data = data[r0 : r1 + 1, tr0 : tr1 + 1]
    box_times = times[r0 : r1 + 1]
    x_box = dist[tr0 : tr1 + 1]
    dt = float(np.median(np.diff(box_times)))

    period = _dominant_period_ns(box_data, dt)
    in_direct_wave = top < _DIRECT_WAVE_PERIODS * period
    try:
        dots, v = _trace_in_box(box_data, box_times, x_box, dt, period, tr0, max_dots)
    except ValueError as exc:
        if in_direct_wave:
            raise ValueError(_IN_DIRECT_WAVE) from exc
        raise
    if in_direct_wave and v > _DIRECT_WAVE_V_MAX_M_NS:
        raise ValueError(_IN_DIRECT_WAVE)
    return dots


def _trace_in_box(
    box_data: np.ndarray,
    box_times: np.ndarray,
    x_box: np.ndarray,
    dt: float,
    period: float,
    tr0: int,
    max_dots: int,
) -> tuple[list[tuple[int, float]], float]:
    """The scan onwards: (dots, the velocity of their fit), or ``ValueError``
    with the plain reason."""
    n_box_tr = box_data.shape[1]
    # Each row's mean across the box taken away: a layer flat across the box
    # goes, a hyperbola's curve stays.
    img = box_data - box_data.mean(axis=1, keepdims=True)
    apex_x, t0, v, best = _scan(img, x_box, float(box_times[0]), float(box_times[-1]), dt, period)
    noise = 1.4826 * float(np.median(np.abs(img - np.median(img))))
    if best < _DETECT_Z * noise:
        raise ValueError("No hyperbola was found in the box.")

    # The lobe to follow, chosen once on the stack of the box (as drawn) along
    # the scan's curve, over the traces near its apex: the only place "strong"
    # is judged, and the same however much of the legs the box holds.
    curve = np.sqrt(t0**2 + 4.0 * (x_box - apex_x) ** 2 / v**2)
    moveout = curve - t0
    near = moveout <= max(_APEX_STACK_PERIODS * period, np.sort(moveout)[_MIN_BOX - 1])
    lobe = _first_strong_lobe(
        *_stack_along(box_data[:, near], box_times, curve[near], period), period
    )
    if lobe is None:
        raise _too_faint()
    lag, sign = lobe
    window = _LOBE_WINDOW_PERIODS * period
    tolerance = _LOBE_TOLERANCE_PERIODS * period

    # On each trace, the crossing into that lobe in a narrow window around
    # where it is expected; none there, no dot.
    found: list[tuple[int, float, float]] = []  # (box column, edge, lobe peak)
    for col in range(n_box_tr):
        expected = curve[col] + lag
        if not box_times[0] <= expected <= box_times[-1]:
            continue
        lo = max(0, int(np.searchsorted(box_times, expected - window)) - 1)
        hi = int(np.searchsorted(box_times, expected + window + 0.5 * period, "right"))
        edges, peaks = _crossings(box_data[lo:hi, col], box_times[lo:hi], sign)
        inside = np.abs(edges - expected) <= window
        if not inside.any():
            continue
        k = int(np.argmin(np.where(inside, np.abs(edges - expected), np.inf)))
        found.append((col, float(edges[k]), float(peaks[k])))
    if not found:
        raise _too_faint()
    cols = np.array([f[0] for f in found])
    peaks = np.array([f[2] for f in found])
    # Measured against the band's strongest traces, not the ones nearest the
    # scan's apex: on a short hyperbola the scan may put a flat curve's apex
    # on noise, and then every noise crossing passed.
    strong = peaks >= _FAINT_FRACTION * float(np.median(np.sort(peaks)[-5:]))
    cols = cols[strong]
    edges = np.array([f[1] for f in found])[strong]

    # Clean: fit, drop the edges that disagree, refit. The scan's apex is the
    # fit's apex guess, moved in to the edges when it lies beyond them (a short
    # hyperbola can scan as a flat curve whose apex is at the box's side).
    if cols.size < MIN_DOTS:
        raise ValueError(_too_few(int(cols.size)))
    x_e = x_box[cols]
    apex_x = float(np.clip(apex_x, x_e.min(), x_e.max()))
    fit = fit_hyperbola(x_e, edges, apex_x)
    resid = np.abs(edges - hyperbola_time(fit, x_e))
    limit = max(_OUTLIER_MADS * float(np.median(resid)), _OUTLIER_FLOOR_SAMPLES * dt)
    keep = resid <= limit
    while True:
        if int(keep.sum()) < MIN_DOTS:
            raise ValueError(_too_few(int(keep.sum())))
        cols, edges, x_e = cols[keep], edges[keep], x_e[keep]
        fit = fit_hyperbola(x_e, edges, apex_x)
        # A dot a lobe away from the rest never stays.
        keep = np.abs(edges - hyperbola_time(fit, x_e)) <= tolerance
        if keep.all():
            break

    # Thin: evenly spaced along the traced extent, each target taking the
    # nearest survivor not already taken, and keeping the apex-nearest.
    apex_i = int(np.argmin(np.abs(x_e - fit.apex_x_m)))
    chosen = set(range(cols.size))
    if cols.size > max_dots:
        picks: list[int] = []
        for target in np.linspace(x_e[0], x_e[-1], max_dots):
            free = [k for k in range(cols.size) if k not in picks]
            picks.append(min(free, key=lambda k: abs(x_e[k] - target)))
        if apex_i not in picks:
            picks.remove(min(picks, key=lambda k: abs(x_e[k] - x_e[apex_i])))
        chosen = set(picks) | {apex_i}
    rest = sorted(chosen - {apex_i})
    order = [apex_i, *rest]
    spacing = float(np.median(np.abs(np.diff(x_box))))
    trusted = _check_trust(x_e[order], edges[order], spacing, period)
    return [(int(tr0 + cols[k]), float(edges[k])) for k in order], trusted.v_m_ns
