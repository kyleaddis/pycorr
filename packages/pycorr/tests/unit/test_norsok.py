"""NORSOK M-506 checks that do not depend on NeqSim's numbers."""

import math

import pytest

from pycorr import InputError, compare, predict
from pycorr.models.norsok import KNOTS

ARGS = {"ph": 4.0, "wall_shear_stress_pa": 5.0, "co2_fugacity_bar": 0.4}


def rate(**changes):
    return predict("norsok-m506", **{**ARGS, **changes})


def hand(kt, exponent, shear_applies, ph_factor, f=0.4, shear=5.0):
    shear_factor = (shear / 19) ** (0.146 + 0.0324 * math.log10(f)) if shear_applies else 1.0
    return kt * f**exponent * shear_factor * ph_factor


def test_low_temperature_rows_use_exponent_036_and_no_shear_at_5c():
    low_ph = 2.0676 - 0.2309 * 4.0
    five = hand(0.42, 0.36, False, low_ph)
    fifteen = hand(1.59, 0.36, True, low_ph)
    twenty = hand(4.762, 0.62, True, low_ph)
    assert rate(temperature_c=5).rate_mm_per_year == pytest.approx(five)
    assert rate(temperature_c=5, wall_shear_stress_pa=150).rate_mm_per_year == pytest.approx(five)
    assert rate(temperature_c=10).rate_mm_per_year == pytest.approx((five + fifteen) / 2)
    assert rate(temperature_c=17.5).rate_mm_per_year == pytest.approx((fifteen + twenty) / 2)


def test_rate_interpolates_between_table_rows():
    at_60, at_80 = rate(temperature_c=60), rate(temperature_c=80)
    mid = rate(temperature_c=65)
    expected = at_60.rate_mm_per_year + 0.25 * (at_80.rate_mm_per_year - at_60.rate_mm_per_year)
    assert mid.rate_mm_per_year == pytest.approx(expected)
    assert mid.components["lower_table_temperature_c"] == 60
    assert mid.components["upper_table_temperature_c"] == 80


@pytest.mark.parametrize("knot", KNOTS, ids=lambda k: f"{k.temperature_c:g}C")
def test_ph_functions_are_continuous(knot):
    # A wrong coefficient shows up as a jump: the 1.061 typo at 5 °C gives 0.046.
    for bound, _ in knot.ph_pieces[:-1]:
        assert bound is not None
        below, above = knot.ph_factor(bound - 1e-9), knot.ph_factor(bound)
        assert abs(above - below) < 0.005


@pytest.mark.parametrize("knot", KNOTS, ids=lambda k: f"{k.temperature_c:g}C")
def test_ph_factor_falls_as_ph_rises(knot):
    factors = [knot.ph_factor(3.5 + 0.05 * i) for i in range(61)]
    assert all(b <= a + 0.005 for a, b in zip(factors, factors[1:], strict=False))


def test_fugacity_from_pressure_or_given():
    computed = rate(co2_fugacity_bar=None, pressure_bar=40, co2_mol_percent=1, temperature_c=60)
    given = rate(co2_fugacity_bar=computed.components["co2_fugacity_bar"], temperature_c=60)
    assert computed.rate_mm_per_year == pytest.approx(given.rate_mm_per_year)
    with pytest.raises(InputError) as error:
        rate(co2_fugacity_bar=None, pressure_bar=40, temperature_c=60)
    assert set(error.value.errors) == {"co2_mol_percent"}


@pytest.mark.parametrize(
    "changes",
    [
        {"temperature_c": 4},
        {"temperature_c": 151},
        {"ph": 3.4},
        {"ph": 6.6},
        {"wall_shear_stress_pa": 0},
    ],
)
def test_outside_the_tables_is_rejected(changes):
    with pytest.raises(InputError):
        rate(**{"temperature_c": 60, **changes})


def test_outside_the_standards_range_warns():
    assert rate(temperature_c=60, co2_fugacity_bar=20).warnings
    assert rate(temperature_c=60, wall_shear_stress_pa=200).warnings
    assert not rate(temperature_c=60).warnings


def test_compare_runs_norsok_only_with_its_inputs():
    base = {"temperature_c": 60, "pressure_bar": 10, "co2_mol_percent": 5, "ph": 5.0}
    assert "norsok-m506" in compare(**base).skipped
    assert "norsok-m506" in compare(**base, wall_shear_stress_pa=10).results


def test_given_fugacity_warns_that_pressure_inputs_were_not_used():
    result = rate(temperature_c=60, pressure_bar=10, co2_mol_percent=5)
    assert any("total pressure and CO2 content were ignored" in w for w in result.warnings)
