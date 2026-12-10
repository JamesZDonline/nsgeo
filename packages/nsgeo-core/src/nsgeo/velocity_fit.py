"""Fit a diffraction hyperbola to picked points, giving velocity and its error.

A point reflector at depth d seen from antenna offset x has two-way time
t = sqrt(t0^2 + (4/v^2)(x - x0)^2). Squared, that is linear in t0^2 and 1/v^2,
so one least-squares solve replaces an iterative fitter (the core may not use
scipy). The apex position x0 is the only nonlinear unknown; it is found by
scanning a small window around the user's guess.

The standard error on v is returned because the residual alone cannot be
trusted: points clustered near the apex fit almost any velocity well, and only
the error says the velocity is unconstrained.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

import numpy as np

from nsgeo.processing.base import retime_ns
from nsgeo.velocity import C_M_PER_NS
from nsgeo.velocity_display import (
    QUANTITY_RDP,
    QUANTITY_VELOCITY,
    RDP_DECIMALS,
    VELOCITY_DECIMALS,
    check_quantity,
    rdp_from_velocity,
    same_velocity,
    velocity_number,
)

__all__ = [
    "CROSSES_CARRY_FIT",
    "HyperbolaFit",
    "POORLY_CONSTRAINED_RATIO",
    "StoredFit",
    "applied_fit_note",
    "fit_at_zero",
    "fit_crosses_carry",
    "fit_hyperbola",
    "fit_number",
    "hyperbola_sample_x",
    "hyperbola_time",
    "poorly_constrained",
    "radar_clock_note",
    "refit",
    "unusable_fit_note",
]

_SEARCH_STEPS = 101

# Why a saved fit whose points lie either side of a carry gives no velocity:
# the distance across a lifted cart is not the distance the radar travelled.
CROSSES_CARRY_FIT = "crosses a carry, so it cannot be measured"


# A fit whose own standard error is over this fraction of its velocity says
# little: its hyperbola is too flat or too short to pin the velocity down.
POORLY_CONSTRAINED_RATIO = 0.2


def poorly_constrained(v_m_ns: float, sigma_m_ns: float) -> bool:
    """Whether a fit's standard error is over `POORLY_CONSTRAINED_RATIO` of its velocity."""
    return sigma_m_ns / v_m_ns > POORLY_CONSTRAINED_RATIO


def fit_number(fit_id: str) -> int:
    """N of a stored fit's id of the form `fit-N`; any other id counts as 0.

    A line hands out `fit-N` ids with N one above the highest it has used."""
    match = re.fullmatch(r"fit-(\d+)", fit_id)
    return int(match.group(1)) if match else 0


@dataclass(frozen=True)
class HyperbolaFit:
    apex_x_m: float
    t0_ns: float
    v_m_ns: float
    v_stderr_m_ns: float
    rms_ns: float
    n_points: int


@dataclass(frozen=True)
class StoredFit:
    """A fit as persisted: trace indices, not metres, and the clicked points.

    A fitted hyperbola measures the RMS velocity down to its own reflector, so
    several fits at several depths are the raw input to a later Dix conversion.
    The (t0, v) pair and the points are kept for that, not just a velocity.
    """

    t0_ns: float
    v_m_ns: float
    v_stderr_m_ns: float
    rms_ns: float
    apex_trace: int
    points: tuple[tuple[int, float], ...]  # (trace index, radar-clock time ns)
    fitted_at: str  # ISO-8601 UTC
    # The radar-clock time `t0_ns`, `v_m_ns`, `v_stderr_m_ns` and `rms_ns` were
    # measured from. `points` are always on the radar clock, so a fit made
    # before time zero relabelled the axis (zero_ns 0.0) needs no conversion.
    zero_ns: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "t0_ns": self.t0_ns,
            "v_m_ns": self.v_m_ns,
            "v_stderr_m_ns": self.v_stderr_m_ns,
            "rms_ns": self.rms_ns,
            "apex_trace": self.apex_trace,
            "points": [[trace, t_ns] for trace, t_ns in self.points],
            "fitted_at": self.fitted_at,
            "zero_ns": self.zero_ns,
        }

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> StoredFit:
        return cls(
            t0_ns=float(doc["t0_ns"]),
            v_m_ns=float(doc["v_m_ns"]),
            v_stderr_m_ns=float(doc["v_stderr_m_ns"]),
            rms_ns=float(doc["rms_ns"]),
            apex_trace=int(doc["apex_trace"]),
            points=tuple((int(trace), float(t_ns)) for trace, t_ns in doc["points"]),
            fitted_at=str(doc["fitted_at"]),
            zero_ns=float(doc.get("zero_ns", 0.0)),
        )


def hyperbola_time(fit: HyperbolaFit, x_m: Any) -> np.ndarray:
    """Two-way time in ns of the fitted hyperbola at positions ``x_m``.

    The one statement of the model outside the solver, so a drawn curve
    cannot drift from the fit it draws.
    """
    dx = np.asarray(x_m, dtype=float) - fit.apex_x_m
    return np.sqrt(fit.t0_ns**2 + (4.0 / fit.v_m_ns**2) * dx**2)


def hyperbola_sample_x(fit: HyperbolaFit, lo_m: float, hi_m: float, n: int) -> np.ndarray:
    """Positions in metres, ascending from ``lo_m`` to ``hi_m``, to draw the
    fitted hyperbola through.

    ``n`` of them are even in the hyperbola's own parameter ``u``
    (``x = apex + a sinh u``, ``t = t0 cosh u``, ``a = v t0 / 2``), so they
    crowd where it bends and thin out along its nearly straight legs, however
    long the line; evenly along the line, a narrow hyperbola on a long line
    got a couple of corners and its peak cut off (#278). The apex is added as
    one more when it lies inside, so the drawn peak is the fit's own. With no
    bend (``t0`` of 0) they are evenly spaced.
    """
    if not hi_m > lo_m:
        raise ValueError(f"hyperbola_sample_x needs lo_m < hi_m, got {lo_m}, {hi_m}")
    apex = fit.apex_x_m
    a = fit.v_m_ns * fit.t0_ns / 2.0
    if not (math.isfinite(a) and a > 0):
        return np.linspace(lo_m, hi_m, n)
    u = np.linspace(math.asinh((lo_m - apex) / a), math.asinh((hi_m - apex) / a), n)
    x = apex + a * np.sinh(u)
    x[0], x[-1] = lo_m, hi_m  # exact ends: sinh(asinh(.)) rounds
    if lo_m < apex < hi_m:
        x = np.union1d(x, [apex])
    return x


def _solve(x_m: np.ndarray, t_ns: np.ndarray, apex_m: float, dof: int) -> HyperbolaFit | str:
    """Solve at a fixed apex; a reason string when no physical hyperbola results.

    Squaring a time with constant error gives var(t^2) ~ (2 t sigma_t)^2, so
    rows are weighted by 1/(2t) to make the errors in y = t^2 even. Without
    that, the covariance below would understate sigma on late (high-leverage)
    points.
    """
    n = x_m.size
    dx2 = (x_m - apex_m) ** 2
    design = np.column_stack([np.ones_like(dx2), dx2])
    y = t_ns**2
    sqrt_w = 1.0 / (2.0 * t_ns)
    design_w = design * sqrt_w[:, None]
    y_w = y * sqrt_w
    coef, _, rank, _ = np.linalg.lstsq(design_w, y_w, rcond=None)
    if rank < 2:
        return "singular"
    intercept, slope = float(coef[0]), float(coef[1])
    if not (np.isfinite(intercept) and np.isfinite(slope)):
        return "nonphysical"
    if intercept <= 0.0 or slope <= 0.0:
        return "nonphysical"
    t0 = np.sqrt(intercept)
    v = 2.0 / np.sqrt(slope)
    s2 = float(np.sum((y_w - design_w @ coef) ** 2)) / dof
    cov = s2 * np.linalg.inv(design_w.T @ design_w)
    sigma_v = float(np.sqrt(cov[1, 1])) / slope**1.5
    rms = float(np.sqrt(np.mean((t_ns - np.sqrt(t0**2 + slope * dx2)) ** 2)))
    if not all(np.isfinite([t0, v, sigma_v, rms])):
        return "nonphysical"
    return HyperbolaFit(apex_m, float(t0), float(v), sigma_v, rms, n)


def fit_hyperbola(
    x_m: np.ndarray, t_ns: np.ndarray, apex_guess_m: float, *, search_m: float = 0.25
) -> HyperbolaFit:
    """Fit t(x) to points; scan the apex within ``search_m`` of the guess."""
    x_m = np.asarray(x_m, dtype=float)
    t_ns = np.asarray(t_ns, dtype=float)
    if x_m.ndim != 1 or t_ns.ndim != 1:
        raise ValueError("Positions and times must each be a one-dimensional list.")
    if x_m.shape != t_ns.shape:
        raise ValueError("Positions and times must be two lists of the same length.")
    if x_m.size < 3:
        raise ValueError(
            f"A velocity fit needs at least 3 points; got {x_m.size}. "
            "Click more points along the hyperbola."
        )
    if not (np.all(np.isfinite(x_m)) and np.all(np.isfinite(t_ns))):
        raise ValueError("Every point must have a finite position and time.")
    if np.any(t_ns <= 0.0):
        raise ValueError(
            "Every point's time must be positive; a hyperbola is fitted to "
            "two-way times measured from the surface."
        )
    if not np.isfinite(apex_guess_m):
        raise ValueError("The apex guess must be a finite position along the profile.")
    if not np.isfinite(search_m) or search_m < 0.0:
        raise ValueError(
            f"The apex search distance must be zero or a positive length; got {search_m}."
        )
    if np.ptp(x_m) == 0.0:
        raise ValueError(
            "All points are at the same position along the profile, so there is "
            "no hyperbola shape to fit. Click points either side of the apex."
        )

    searched = search_m > 0.0
    if searched:
        if x_m.size < 4:
            raise ValueError(
                "Searching for the apex fits three unknowns, so it needs at least "
                f"4 points; got {x_m.size}. Click another point."
            )
        apexes = np.linspace(apex_guess_m - search_m, apex_guess_m + search_m, _SEARCH_STEPS)
    else:
        apexes = np.array([apex_guess_m])
    dof = x_m.size - (3 if searched else 2)
    results = [_solve(x_m, t_ns, float(a), dof) for a in apexes]
    fits = [r for r in results if isinstance(r, HyperbolaFit)]
    if not fits:
        if "singular" in results:
            raise ValueError(
                "These points are all the same distance from the apex, so they "
                "give no lever arm to measure the hyperbola's curvature. Click "
                "points at a range of distances from the apex."
            )
        raise ValueError(
            "These points open upward (time falls away from the apex) or give a "
            "non-physical hyperbola, so no velocity can be fitted. Check that "
            "the points follow a diffraction, not a flat reflector."
        )
    best = min(fits, key=lambda f: f.rms_ns)
    if best.v_m_ns > C_M_PER_NS:
        raise ValueError(
            f"The fitted velocity, {best.v_m_ns:.3f} m/ns, exceeds the speed of "
            f"light in air (C_M_PER_NS = {C_M_PER_NS:.3f} m/ns); the points are "
            "too flat to be a diffraction hyperbola."
        )
    return best


def fit_crosses_carry(fit: StoredFit, carries: np.ndarray, left_out: Collection[int] = ()) -> bool:
    """Whether `fit`'s points not on a trace in `left_out` lie either side of a
    carry. `carries` is the line's per-step carry flags; a point past either
    end of the line counts as the end trace. Needs no time zero: the rule
    `refit` refuses by, for a caller that cannot measure the fit."""
    flags = np.asarray(carries, dtype=bool)
    traces = [min(max(trace, 0), flags.size) for trace, _ in fit.points if trace not in left_out]
    return bool(traces) and bool(flags[min(traces) : max(traces)].any())


def refit(
    fit: StoredFit,
    distance_m: np.ndarray,
    zero_ns: float,
    left_out: Collection[int] = (),
    carries: np.ndarray | None = None,
) -> HyperbolaFit:
    """Fit `fit`'s clicked points again, measuring time from `zero_ns`.

    Each point's x is the line's distance at its trace (clamped to the line);
    its t is its radar-clock time minus `zero_ns`. The apex guess is the first
    click of the points that remain. Points on a trace in `left_out` (trimmed
    traces) are not used. `carries` is the line's per-step carry flags (True
    where the step after trace i is a carry), or None for none. Raises
    `ValueError(CROSSES_CARRY_FIT)` when the remaining points lie either side
    of a carry, and `ValueError` as `fit_hyperbola` does.
    """
    distance_m = np.asarray(distance_m, dtype=float)
    last = len(distance_m) - 1
    points = [(trace, t_ns) for trace, t_ns in fit.points if trace not in left_out]
    traces = [min(max(trace, 0), last) for trace, _ in points]
    x = np.array([distance_m[trace] for trace in traces], dtype=float)
    t = np.array([float(retime_ns(t_ns, 0.0, zero_ns)) for _, t_ns in points], dtype=float)
    if x.size == 0:
        raise ValueError("The fit has no points to measure again.")
    if carries is not None and fit_crosses_carry(fit, carries, left_out):
        raise ValueError(CROSSES_CARRY_FIT)
    return fit_hyperbola(x, t, float(x[0]))


def fit_at_zero(
    fit: StoredFit,
    distance_m: np.ndarray,
    zero_ns: float,
    left_out: Collection[int] = (),
    carries: np.ndarray | None = None,
) -> StoredFit:
    """`fit` measured from `zero_ns` with the ruler `distance_m`: its points
    not on a trace in `left_out`, fitted again. Always fitted again, because a
    saved fit is a record of clicked traces and the line's ruler may not be the
    one it was made on; on the same ruler and zero it gives the saved numbers.
    Raises `ValueError` as `refit` does, including `CROSSES_CARRY_FIT`."""
    again = refit(fit, distance_m, zero_ns, left_out, carries)
    distance_m = np.asarray(distance_m, dtype=float)
    return dataclasses.replace(
        fit,
        t0_ns=again.t0_ns,
        v_m_ns=again.v_m_ns,
        v_stderr_m_ns=again.v_stderr_m_ns,
        rms_ns=again.rms_ns,
        apex_trace=int(np.argmin(np.abs(distance_m - again.apex_x_m))),
        zero_ns=zero_ns,
    )


def radar_clock_note(
    first_break_ns: float,
    dt_ns: float,
    v_now: float | None,
    v_from_break: float | None,
    quantity: str = QUANTITY_VELOCITY,
) -> str:
    """The strip's note when times run from the radar's own zero and the first
    break is more than half a sample away from it; "" otherwise. The corrected
    fit is named in `quantity` (`nsgeo.velocity_display`), and its percent is
    the change in that quantity."""
    check_quantity(quantity)
    if abs(first_break_ns) <= dt_ns / 2.0:
        return ""
    text = f"Times are from the radar's own zero; the first break is at {first_break_ns:.1f} ns."
    if v_now is not None and v_from_break is not None:
        if quantity == QUANTITY_RDP:
            now, then = rdp_from_velocity(v_now), rdp_from_velocity(v_from_break)
            value = f"an RDP of {then:.{RDP_DECIMALS}f}"
        else:
            now, then = v_now, v_from_break
            value = f"{then:.{VELOCITY_DECIMALS}f} m/ns"
        percent = (then / now - 1.0) * 100.0
        text += f" Measured from the first break, this fit would be {value} ({percent:+.1f}%)."
    return text + " Add a Time zero step to measure from it."


def applied_fit_note(applied_v: float, current_v: float) -> str:
    """Says so when the velocity applied from a fit is not what the fit now
    measures; "" when the two read the same at `VELOCITY_DECIMALS`."""
    if same_velocity(applied_v, current_v):
        return ""
    return f"applied {velocity_number(applied_v)}; now measures {velocity_number(current_v)}"


def unusable_fit_note(reason: str) -> str:
    """Why a stored fit cannot be used now. Neutral about the cause: every fit is
    refitted, so one can fail with no new time zero (#262)."""
    return f"cannot be measured: {reason}"
