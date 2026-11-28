"""FREECORP 2.0 checks that do not depend on the manual's figures."""

import json
import math

import pytest

from pycorr import InputError, compare, polarization, predict
from pycorr.models.freecorp import co2_solubility, co2_water_ph, h2s_dissociation, water_ph

ARGS = {
    "temperature_c": 40,
    "pressure_bar": 5,
    "co2_mol_percent": 50,
    "velocity_m_s": 2,
    "diameter_m": 0.1,
    "ph": 4.5,
}


def run(**changes):
    return predict("freecorp", **{**ARGS, **changes})


def test_co2_saturated_water_ph_at_25c_and_1_bar():
    # Textbook value for water under 1 bar CO2 is about 3.9.
    assert co2_water_ph(25, 1, 1) == pytest.approx(3.92, abs=0.02)


def test_ph_defaults_to_co2_water_ph():
    result = run(ph=None)
    expected = co2_water_ph(40, 5, 2.5)
    assert result.components["ph"] == pytest.approx(expected)


def test_currents_balance_at_the_corrosion_potential():
    c = run().components
    cathodic = c["h_reduction_a_m2"] + c["h2co3_reduction_a_m2"] + c["h2o_reduction_a_m2"]
    assert c["corrosion_current_a_m2"] == pytest.approx(cathodic, rel=1e-9)
    assert c["h_reduction_a_m2"] < c["h_limiting_current_a_m2"]
    assert c["h2co3_reduction_a_m2"] < c["h2co3_limiting_current_a_m2"]


def test_rate_is_faradays_law_on_the_corrosion_current():
    result = run()
    # Fe: 55.845 g/mol, 2 electrons, 7.87 g/cm3, 365-day year.
    per_amp = 55.845e-3 / (2 * 96485 * 7870) * 365 * 24 * 3600 * 1000
    assert per_amp == pytest.approx(1.1597, abs=1e-4)
    assert result.rate_mm_per_year == pytest.approx(
        result.components["corrosion_current_a_m2"] * per_amp
    )


def test_dissolved_co2_uses_partial_pressure_and_falls_with_salt():
    fresh = run().components["dissolved_co2_mol_l"]
    assert fresh == pytest.approx(co2_solubility(40) * 2.5)
    salty = run(ionic_strength_molar=1.0).components["dissolved_co2_mol_l"]
    assert salty == pytest.approx(fresh * 10**-0.075)


def test_flow_raises_the_rate_and_geometry_matters():
    slow, fast = run(velocity_m_s=0.5), run(velocity_m_s=10)
    assert fast.rate_mm_per_year > slow.rate_mm_per_year
    cylinder = run(geometry="rotating_cylinder")
    assert cylinder.rate_mm_per_year != pytest.approx(run().rate_mm_per_year)


def test_flow_factor_tends_to_one_for_thick_boundary_layers():
    # coth(x) -> 1 when the mass transfer layer is much thicker than the reaction layer.
    assert run(velocity_m_s=0.01).components["flow_factor"] == pytest.approx(1.0, abs=1e-6)
    assert run(velocity_m_s=50).components["flow_factor"] > 1.0


def test_laminar_pipe_flow_warns():
    result = run(velocity_m_s=0.01, diameter_m=0.01)
    assert any("turbulent" in w for w in result.warnings)
    assert not any("turbulent" in w for w in run().warnings)


def test_rejects_an_unknown_geometry():
    with pytest.raises(InputError) as error:
        run(geometry="disc")
    assert "geometry" in error.value.errors


def test_rate_rises_with_temperature_and_co2_on_bare_steel():
    assert run(temperature_c=60).rate_mm_per_year > run().rate_mm_per_year
    assert run(co2_mol_percent=100).rate_mm_per_year > run().rate_mm_per_year
    assert math.isfinite(run(temperature_c=150, pressure_bar=1000).rate_mm_per_year)


def test_compare_includes_freecorp():
    inputs = {k: v for k, v in ARGS.items()}
    assert "freecorp" in compare(**inputs).results


def test_polarization_curves_meet_at_the_corrosion_point():
    result = run()
    curves = polarization("freecorp", **ARGS)
    assert curves.corrosion_potential_v == pytest.approx(
        result.components["corrosion_potential_v_she"]
    )
    assert curves.corrosion_current_a_m2 == pytest.approx(
        result.components["corrosion_current_a_m2"]
    )
    assert set(curves.cathodic) == {
        "h_reduction_a_m2",
        "h2co3_reduction_a_m2",
        "h2o_reduction_a_m2",
    }
    assert set(curves.anodic) == {"iron_dissolution_a_m2"}
    # Default sweep runs through the corrosion potential, cathodic below and anodic above.
    e = curves.potentials_v
    assert e[0] < curves.corrosion_potential_v < e[-1]
    assert curves.net[0] < 0 < curves.net[-1]
    assert list(e) == sorted(e)


def test_polarization_at_chosen_potentials_matches_the_rate_calculation():
    c = run().components
    curves = polarization("freecorp", [c["corrosion_potential_v_she"], -0.9], **ARGS)
    assert curves.cathodic["h_reduction_a_m2"][0] == pytest.approx(c["h_reduction_a_m2"])
    assert curves.net[0] == pytest.approx(0, abs=1e-9)
    # Far below the corrosion potential H+ is at its limiting current.
    assert curves.cathodic["h_reduction_a_m2"][1] == pytest.approx(
        c["h_limiting_current_a_m2"], rel=1e-3
    )


def test_polarization_validates_inputs_and_potentials():
    with pytest.raises(InputError) as error:
        polarization("freecorp", **{**ARGS, "pressure_bar": -1})
    assert "pressure_bar" in error.value.errors
    with pytest.raises(InputError) as error:
        polarization("freecorp", [float("nan")], **ARGS)
    assert "potentials" in error.value.errors
    with pytest.raises(InputError):
        polarization("freecorp", [], **ARGS)
    # Warnings carry over, from the input check and from the model.
    slow = polarization("freecorp", **{**ARGS, "velocity_m_s": 0.0005, "diameter_m": 0.01})
    assert any("Liquid velocity of 0.0005 m/s" in w for w in slow.warnings)
    assert any("turbulent" in w for w in slow.warnings)


def test_polarization_to_dict_is_json_ready():
    data = polarization("freecorp", [-0.6, -0.5], **ARGS).to_dict()
    json.dumps(data, allow_nan=False)
    assert data["reference_electrode"] == "SHE"
    assert len(data["net_a_m2"]) == len(data["potentials_v"]) == 2


# H2S (manual sections 2.2, 3.3 and 3.4).


def test_h2s_first_dissociation_constant_is_pka_7_at_25c():
    assert -math.log10(h2s_dissociation(25)) == pytest.approx(6.98, abs=0.05)


def test_h2s_saturated_water_ph_at_25c_and_1_bar():
    # Textbook value for water under 1 bar H2S is about 4.0.
    assert water_ph(25, 1, 0, 1) == pytest.approx(4.0, abs=0.05)
    assert water_ph(25, 1, 1, 0) == pytest.approx(co2_water_ph(25, 1, 1))


def test_no_h2s_leaves_the_co2_result_unchanged():
    assert run(h2s_mol_percent=0) == run()
    assert not any("h2s" in name or "bisulfide" in name for name in run().components)


def test_h2s_adds_its_reaction_and_the_currents_balance():
    result = run(h2s_mol_percent=1)
    c = result.components
    cathodic = sum(c[f"{r}_reduction_a_m2"] for r in ("h", "h2co3", "h2s", "h2o"))
    assert c["corrosion_current_a_m2"] == pytest.approx(cathodic, rel=1e-9)
    assert c["h2s_partial_pressure_bar"] == pytest.approx(0.05)
    assert 0 < c["bisulfide_coverage"] < 1
    assert c["h2s_reduction_a_m2"] < c["h2s_limiting_current_a_m2"]
    assert any("Iron sulfide" in w for w in result.warnings)


def test_a_trace_of_h2s_slows_co2_corrosion():
    # The manual's Figure 33: 0.05 mbar of H2S cuts the CO2 rate by more than half.
    clean = run(ph=5, h2s_mol_percent=0).rate_mm_per_year
    assert run(ph=5, h2s_mol_percent=0.001).rate_mm_per_year < clean / 2


def test_more_h2s_corrodes_faster_once_present():
    rates = [run(h2s_mol_percent=x).rate_mm_per_year for x in (0.01, 0.1, 1, 10)]
    assert rates == sorted(rates)


def test_h2s_without_co2_and_inert_gas_both_work():
    sour = run(co2_mol_percent=0, h2s_mol_percent=10, ph=None)
    assert sour.components["h2co3_reduction_a_m2"] == 0
    assert sour.components["ph"] == pytest.approx(water_ph(40, 5, 0, 0.5))
    inert = run(co2_mol_percent=0, ph=4)
    assert inert.rate_mm_per_year > 0


def test_co2_and_h2s_together_cannot_exceed_100_percent():
    with pytest.raises(InputError) as error:
        run(co2_mol_percent=60, h2s_mol_percent=50)
    assert set(error.value.errors) == {"h2s_mol_percent"}


def test_polarization_includes_h2s_reduction_only_with_h2s():
    sour = polarization("freecorp", **{**ARGS, "h2s_mol_percent": 1})
    assert list(sour.cathodic) == [
        "h_reduction_a_m2",
        "h2co3_reduction_a_m2",
        "h2s_reduction_a_m2",
        "h2o_reduction_a_m2",
    ]
    assert "h2s_reduction_a_m2" not in polarization("freecorp", **ARGS).cathodic
