"""The fits a velocity dialog lists: each line's fits measured at its current
time zero and with its antenna separation.
"""

from __future__ import annotations

from nsgeo.velocity_fit import (
    CROSSES_CARRY_FIT,
    StoredFit,
    fit_at_zero,
    fit_crosses_carry,
    fit_lead_ns,
)

from nsgeo_qgis.session import SiteSession

Ref = tuple[str, str]  # (line key, fit id): every line has a fit-1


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
