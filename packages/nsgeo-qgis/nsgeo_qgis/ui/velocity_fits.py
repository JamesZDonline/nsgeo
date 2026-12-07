"""The fits a velocity dialog lists: each line's fits measured at its current
time zero and with its antenna separation, and which of them disagree with one
another.

A pair whose velocities differ by more than 2 * sqrt(s1^2 + s2^2) is
flagged. That is a passive diagnostic, not a refusal: it says the ground looks
layered, which a later Dix conversion acts on.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import TypeVar

from nsgeo.velocity_fit import (
    CROSSES_CARRY_FIT,
    StoredFit,
    fit_at_zero,
    fit_crosses_carry,
    fit_lead_ns,
)

from nsgeo_qgis.session import SiteSession

Ref = tuple[str, str]  # (line key, fit id): every line has a fit-1
_K = TypeVar("_K")

# Two fits disagree when their velocities differ by more than this many
# combined standard errors. 1 would cry wolf on about a third (31.7%) of pairs
# that are genuinely identical; 2 flags about 4.6%, the conventional line.
_DISAGREEMENT_SIGMAS = 2.0


def disagreeing_fit_ids(fits: Mapping[_K, StoredFit]) -> frozenset[_K]:
    """Keys of every fit that disagrees with at least one other: velocities
    further apart than `_DISAGREEMENT_SIGMAS` times the two standard errors
    combined in quadrature."""
    items = list(fits.items())
    flagged: set[_K] = set()
    for i, (id_a, a) in enumerate(items):
        for id_b, b in items[i + 1 :]:
            combined = math.hypot(a.v_stderr_m_ns, b.v_stderr_m_ns)
            if abs(a.v_m_ns - b.v_m_ns) > _DISAGREEMENT_SIGMAS * combined:
                flagged.update((id_a, id_b))
    return frozenset(flagged)


def line_fit_model(session: SiteSession, key: str) -> tuple[float, float]:
    """The antenna separation and lead line `key`'s fits are measured with
    (#296): the line's separation (0 m when not set) and, when its stack has an
    enabled Time zero step, the air wave's time across it, else 0."""
    antsep = float(session.line_for_key(key).fit_antsep_m)
    zero_set = session.stack_for(key, insert=False).sets_time_zero()
    return antsep, float(fit_lead_ns(antsep, zero_set))


def fits_at_line_zero(
    session: SiteSession, key: str
) -> tuple[dict[str, StoredFit], dict[str, str]]:
    """Each stored fit of line `key` measured from its points with the line's
    measuring axis (the wheel, on a GPS line), its current time zero and its
    antenna separation and lead (`line_fit_model`), and
    the reasons any could not be: `CROSSES_CARRY_FIT` for one whose points lie
    either side of a carry. Without a distance calibration, the stored fits as
    they are; without a known zero too, except that one across a carry is
    still refused (finding a carry needs no zero)."""
    line = session.line_for_key(key)
    stored = dict(line.velocity_fits)
    if not stored:
        return {}, {}
    zero = session.line_zero(key, load=True)
    try:
        axis = line.measuring_axis()
    except ValueError:
        return stored, {}
    if zero is None:
        left_out = line.trimmed_traces()
        return stored, {
            fit_id: CROSSES_CARRY_FIT
            for fit_id, fit in stored.items()
            if fit_crosses_carry(fit, axis.carries, left_out)
        }
    antsep, lead = line_fit_model(session, key)
    fits: dict[str, StoredFit] = {}
    failed: dict[str, str] = {}
    for fit_id, fit in stored.items():
        try:
            fits[fit_id] = fit_at_zero(
                fit,
                axis.metres,
                zero,
                line.trimmed_traces(),
                axis.carries,
                antsep_m=antsep,
                lead_ns=lead,
            )
        except ValueError as exc:
            fits[fit_id] = fit
            failed[fit_id] = str(exc)
    return fits, failed
