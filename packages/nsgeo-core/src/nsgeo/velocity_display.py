"""How a velocity is written for the user: in m/ns, or as relative dielectric
permittivity, RDP = (c/v)^2 (#289).

Display only. Velocities are stored, fitted and applied in m/ns; this module
turns one into text. One precision constant per quantity, so every velocity
readout in the plugin shows it the same way: three decimals of m/ns, one of
RDP (more would be an illusion of precision). `same_velocity` is the one rule
for "is this still that velocity?" behind a box showing those decimals.

A fit's standard error converts to first order: RDP = c^2 / v^2, so
sigma_RDP = 2 * RDP * sigma_v / v.
"""

from __future__ import annotations

import math

from nsgeo.velocity import C_M_PER_NS

__all__ = [
    "QUANTITIES",
    "QUANTITY_RDP",
    "QUANTITY_VELOCITY",
    "RDP_DECIMALS",
    "VELOCITY_DECIMALS",
    "check_quantity",
    "rdp_from_velocity",
    "rdp_number",
    "rdp_sigma",
    "same_velocity",
    "velocity_fit_text",
    "velocity_number",
    "velocity_text",
]

QUANTITY_VELOCITY = "velocity"
QUANTITY_RDP = "rdp"
QUANTITIES = (QUANTITY_VELOCITY, QUANTITY_RDP)

VELOCITY_DECIMALS = 3
RDP_DECIMALS = 1


def rdp_from_velocity(v_m_ns: float) -> float:
    """The relative permittivity a velocity implies: (c / v)^2."""
    if not (math.isfinite(v_m_ns) and v_m_ns > 0.0):
        raise ValueError(f"a velocity must be positive and finite, got {v_m_ns}")
    return (C_M_PER_NS / v_m_ns) ** 2


def rdp_sigma(v_m_ns: float, sigma_m_ns: float) -> float:
    """The standard error of the RDP a velocity implies, to first order:
    2 * RDP * sigma_v / v. Refuses a velocity as `rdp_from_velocity` does."""
    return 2.0 * rdp_from_velocity(v_m_ns) * sigma_m_ns / v_m_ns


def velocity_number(v_m_ns: float) -> str:
    """A velocity in m/ns to `VELOCITY_DECIMALS`, with no unit: `0.117`."""
    return f"{v_m_ns:.{VELOCITY_DECIMALS}f}"


def rdp_number(rdp: float) -> str:
    """An RDP to `RDP_DECIMALS`: `6.6`."""
    return f"{rdp:.{RDP_DECIMALS}f}"


def same_velocity(a_m_ns: float, b_m_ns: float) -> bool:
    """Whether two velocities read the same at `VELOCITY_DECIMALS`: the test
    for a box showing that many decimals still holding a given velocity."""
    return round(a_m_ns, VELOCITY_DECIMALS) == round(b_m_ns, VELOCITY_DECIMALS)


def check_quantity(quantity: str) -> None:
    """`ValueError` unless `quantity` is one of `QUANTITIES`."""
    if quantity not in QUANTITIES:
        raise ValueError(f"unknown quantity {quantity!r}; expected one of {QUANTITIES}")


def velocity_text(v_m_ns: float, quantity: str) -> str:
    """`v = 0.100 m/ns` or `RDP = 9.0`."""
    check_quantity(quantity)
    if quantity == QUANTITY_RDP:
        return f"RDP = {rdp_from_velocity(v_m_ns):.{RDP_DECIMALS}f}"
    return f"v = {v_m_ns:.{VELOCITY_DECIMALS}f} m/ns"


def velocity_fit_text(v_m_ns: float, sigma_m_ns: float, quantity: str) -> str:
    """A fit's value and standard error, padded to a fixed width for a
    monospaced read-out: `v = 0.101 ± 0.003 m/ns` or `RDP =  8.8 ±  0.6`."""
    check_quantity(quantity)
    if quantity == QUANTITY_RDP:
        rdp = rdp_from_velocity(v_m_ns)
        sigma = rdp_sigma(v_m_ns, sigma_m_ns)
        d, w = RDP_DECIMALS, RDP_DECIMALS + 3
        return f"RDP = {rdp:{w}.{d}f} ± {sigma:{w}.{d}f}"
    d, w = VELOCITY_DECIMALS, VELOCITY_DECIMALS + 2
    return f"v = {v_m_ns:{w}.{d}f} ± {sigma_m_ns:{w}.{d}f} m/ns"
