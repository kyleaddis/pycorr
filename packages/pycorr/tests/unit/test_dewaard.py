"""Hand calculations from the papers' equations, independent of pycorr's code."""

import math

import pytest

from pycorr import InputError, predict
from pycorr.thermo import co2_fugacity_coefficient

BASE = {"temperature_c": 25, "pressure_bar": 1.0, "co2_mol_percent": 100.0}
FLOW = {"velocity_m_s": 2.0, "diameter_m": 0.1}
LOG_F_25C = 0.0031 - 1.4 / 298.15  # log10 fugacity at 1 bar CO2, 25 °C


def run91(**changes):
    return predict("dewaard-1991", **{**BASE, **changes})


def run95(**changes):
    return predict("dewaard-1995", **{**BASE, **FLOW, **changes})


def test_fugacity_coefficient_is_capped_at_250_bar():
    assert co2_fugacity_coefficient(60, 400) == co2_fugacity_coefficient(60, 250)


def test_1991_hand_calculation():
    result = run91(ph=4.5)
    c = result.components
    assert c["base_rate_mm_per_year"] == pytest.approx(
        10 ** (5.8 - 1710 / 298.15 + 0.67 * LOG_F_25C)
    )
    assert c["co2_ph"] == pytest.approx(3.71 + 0.00417 * 25 - 0.5 * LOG_F_25C)
    # Eq 8: FeCO3 (5.4 - 0.66 log f) is below Fe3O4 (1.36 + 1307/T ...) at 25 °C
    assert c["saturation_ph"] == pytest.approx(5.4 - 0.66 * LOG_F_25C)
    assert c["ph_factor"] == pytest.approx(10 ** (0.32 * (c["saturation_ph"] - 4.5)))  # Eq 9
    assert result.rate_mm_per_year == pytest.approx(c["base_rate_mm_per_year"] * c["ph_factor"])


def test_1991_saturation_ph_switches_to_magnetite_when_hot():
    c = run91(temperature_c=80).components
    log_f = math.log10(c["co2_fugacity_bar"])
    assert c["saturation_ph"] == pytest.approx(1.36 + 1307 / 353.15 - 0.17 * log_f)


def test_1991_ph_above_saturation_uses_eq_10_and_warns():
    result = run91(ph=6.0)
    excess = 6.0 - result.components["saturation_ph"]
    assert result.components["ph_factor"] == pytest.approx(10 ** (-0.13 * excess**1.6))
    assert any("very low CO2 pressures" in w for w in result.warnings)


def test_1991_ph_factor_is_continuous_and_falls_with_ph():
    sat = run91().components["saturation_ph"]
    below, above = run91(ph=sat - 1e-9), run91(ph=sat + 1e-9)
    assert below.rate_mm_per_year == pytest.approx(above.rate_mm_per_year)
    rates = [run91(ph=ph).rate_mm_per_year for ph in (3.5, 4.5, 5.5, 6.5)]
    assert rates == sorted(rates, reverse=True)


def test_1991_no_ph_means_saturated_water():
    assert run91().components["ph_factor"] == 1


def test_1991_ph_correction_is_not_combined_with_scale():
    hot = {"temperature_c": 120, "pressure_bar": 10}
    scaled = run91(**hot, ph=4.0)
    assert scaled.components["scale_factor"] < 1
    assert scaled.components["ph_factor"] == 1
    assert scaled.warnings
    bare = run91(**hot, ph=4.0, apply_scale=False)
    assert bare.components["ph_factor"] > 1 and bare.components["scale_factor"] == 1


def test_1991_scale_factor_is_one_below_scaling_temperature():
    c = run91(temperature_c=60).components
    assert c["scaling_temperature_c"] > 60 and c["scale_factor"] == 1
    hot = run91(temperature_c=120).components
    log_f = math.log10(hot["co2_fugacity_bar"])
    assert hot["scale_factor"] == pytest.approx(10 ** (2400 / 393.15 - 0.6 * log_f - 6.7))


def test_1995_hand_calculation():
    # Eq 8 and Eq 10 with CO2 partial pressure (1 bar here, so log terms vanish)
    ph_co2 = 3.82 + 0.00384 * 25
    vr = 10 ** (4.93 - 1119 / 298.15 - 0.34 * (3.8 - ph_co2))
    vm = 2.45 * 2**0.8 / 0.1**0.2
    assert run95(ph=3.8).rate_mm_per_year == pytest.approx(1 / (1 / vr + 1 / vm))


def test_1995_reaction_rate_matches_eq_11():
    # The paper combines Eqs 8 and 10a into Eq 11, printing rounded coefficients.
    for t, p, ph in [(20, 0.5, 4.0), (40, 2.5, 3.9), (60, 6.0, 5.5)]:
        vr = run95(temperature_c=t, pressure_bar=p, ph=ph).components["reaction_rate_mm_per_year"]
        eq11 = 6.23 - 1119 / (t + 273.15) + 0.0013 * t + 0.41 * math.log10(p) - 0.34 * ph
        assert math.log10(vr) == pytest.approx(eq11, abs=0.002)


def test_1995_default_ph_is_co2_water_ph():
    c = run95().components
    assert run95(ph=c["co2_ph"]).rate_mm_per_year == pytest.approx(run95().rate_mm_per_year)


def test_1995_composition_factors():
    st52 = run95(ph=4.0)
    normalised = run95(ph=4.0, steel="normalised", carbon_percent=0.18, chromium_percent=0.08)
    c = normalised.components
    assert c["carbon_factor"] == pytest.approx(1 + 4.5 * 0.18)  # Eq 18
    assert c["chromium_factor"] == pytest.approx(1 / (1 + 2.3 * 0.08))  # Eq 17
    # Both fits describe St-52, so they should roughly agree (not exactly: separate fits)
    assert normalised.rate_mm_per_year == pytest.approx(st52.rate_mm_per_year, rel=0.25)
    qt = run95(ph=4.0, steel="quenched_tempered", chromium_percent=1.0)
    assert qt.components["carbon_factor"] == 1
    assert qt.components["chromium_factor"] == pytest.approx(1 / 2.4)  # Eq 19
    vr = 10 ** (5.07 - 1119 / 298.15 - 0.34 * (4.0 - (3.82 + 0.00384 * 25)))  # Eq 21
    vm = 2.7 * 2**0.8 / 0.1**0.2  # Eq 22
    assert qt.rate_mm_per_year == pytest.approx(1 / (1 / vr + 1 / vm) / 2.4)


def test_1995_composition_inputs_are_required_or_warned():
    with pytest.raises(InputError) as error:
        run95(steel="normalised")
    assert set(error.value.errors) == {"carbon_percent", "chromium_percent"}
    with pytest.raises(InputError):
        run95(steel="unknown")
    assert run95(carbon_percent=0.2).warnings
    assert run95(steel="quenched_tempered", chromium_percent=1, carbon_percent=0.2).warnings


def test_1995_warns_outside_fitted_range():
    assert run95(pressure_bar=10).warnings
    assert run95(velocity_m_s=0.5).warnings
    assert run95(temperature_c=90).warnings
    assert not run95(temperature_c=40, velocity_m_s=5).warnings


@pytest.mark.parametrize("model", ["dewaard-1991", "dewaard-1995"])
def test_trends(model):
    def rate(**changes):
        extra = FLOW if model == "dewaard-1995" else {}
        return predict(model, **{**BASE, **extra, "ph": 4.0, **changes}).rate_mm_per_year

    assert rate(ph=3.5) > rate(ph=5.0)
    assert rate(temperature_c=50) > rate()
    assert rate(pressure_bar=10.0) > rate()


def test_1995_flow_effect():
    assert run95(velocity_m_s=5.0).rate_mm_per_year > run95().rate_mm_per_year


def test_1995_scale_factor_is_eq_13():
    c = run95(temperature_c=100, pressure_bar=5).components
    assert c["scale_factor"] == pytest.approx(10 ** (2400 / 373.15 - 0.44 * math.log10(5) - 6.7))
    assert run95(temperature_c=40).components["scale_factor"] == 1


def test_stagnant_flow_is_rejected():
    with pytest.raises(InputError) as error:
        run95(velocity_m_s=0)
    assert set(error.value.errors) == {"velocity_m_s"}


def test_out_of_range_temperature_warns():
    assert run91(temperature_c=145).warnings
    assert not run91().warnings


def test_1991_scaling_temperature_is_left_out_when_it_does_not_exist():
    result = run91(pressure_bar=1e-11, co2_mol_percent=10)
    assert "scaling_temperature_c" not in result.components
    assert any("scaling temperature" in w for w in result.warnings)
    assert run91().components["scaling_temperature_c"] == pytest.approx(85.0, abs=0.5)
