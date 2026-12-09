"""How the Profile panel writes a velocity: in m/ns or as relative permittivity
(RDP = (c/v)^2), with one precision constant each (#289)."""

from __future__ import annotations

import math

import pytest
from nsgeo.velocity import C_M_PER_NS
from nsgeo.velocity_display import (
    QUANTITIES,
    QUANTITY_RDP,
    QUANTITY_VELOCITY,
    RDP_DECIMALS,
    VELOCITY_DECIMALS,
    rdp_from_velocity,
    rdp_number,
    rdp_sigma,
    same_velocity,
    velocity_fit_text,
    velocity_number,
    velocity_text,
)


def test_the_two_quantities_and_their_precision():
    assert QUANTITIES == (QUANTITY_VELOCITY, QUANTITY_RDP) == ("velocity", "rdp")
    assert VELOCITY_DECIMALS == 3  # the owner's choice for every Profile panel readout
    assert RDP_DECIMALS == 1


def test_rdp_of_a_tenth_of_a_metre_per_ns_is_about_nine():
    assert rdp_from_velocity(0.1) == pytest.approx(8.98755, abs=1e-5)
    assert rdp_from_velocity(C_M_PER_NS) == pytest.approx(1.0)


@pytest.mark.parametrize("v", [0.0, -0.1, math.nan, math.inf])
def test_rdp_refuses_a_velocity_that_is_not_positive_and_finite(v):
    with pytest.raises(ValueError):
        rdp_from_velocity(v)


def test_velocity_text_in_each_quantity():
    assert velocity_text(0.1, QUANTITY_VELOCITY) == "v = 0.100 m/ns"
    assert velocity_text(0.08, QUANTITY_RDP) == "RDP = 14.0"
    assert velocity_text(0.1, QUANTITY_RDP) == "RDP = 9.0"


def test_fit_text_converts_the_plus_minus():
    # sigma_RDP = 2 * RDP * sigma_v / v: 2 * 8.776 * 0.0034 / 0.1012 = 0.59
    assert velocity_fit_text(0.1012, 0.0034, QUANTITY_RDP) == "RDP =  8.8 ±  0.6"
    assert velocity_fit_text(0.1012, 0.0034, QUANTITY_VELOCITY) == "v = 0.101 ± 0.003 m/ns"


@pytest.mark.parametrize("quantity", QUANTITIES)
def test_fit_text_keeps_its_width(quantity):
    # The strip is monospaced and formatted to a fixed width (no tabular figures).
    widths = {len(velocity_fit_text(v, 0.001, quantity)) for v in (0.05, 0.1, 0.2)}
    assert len(widths) == 1


def test_an_unknown_quantity_is_refused():
    with pytest.raises(ValueError):
        velocity_text(0.1, "depth")
    with pytest.raises(ValueError):
        velocity_fit_text(0.1, 0.001, "depth")


def test_numbers_at_the_display_precision():
    assert velocity_number(0.11695) == "0.117"
    assert velocity_number(0.1) == "0.100"
    assert rdp_number(6.5678) == "6.6"


def test_rdp_sigma_is_first_order():
    v, s = 0.1, 0.002
    assert rdp_sigma(v, s) == pytest.approx(2 * rdp_from_velocity(v) * s / v)
    assert rdp_number(rdp_from_velocity(v)) == "9.0"
    assert rdp_number(rdp_sigma(v, s)) == "0.4"


def test_rdp_sigma_refuses_what_rdp_refuses():
    with pytest.raises(ValueError):
        rdp_sigma(0.0, 0.001)


def test_same_velocity_at_three_decimals():
    assert same_velocity(0.08012345678, 0.0801)
    assert same_velocity(0.1004, 0.1)
    assert not same_velocity(0.0812, 0.0801)
