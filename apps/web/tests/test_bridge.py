"""The JSON interface the page uses (apps/web/py/bridge.py)."""

import json

import pycorr

BASE = {"temperature_c": 60, "pressure_bar": 10, "co2_mol_percent": 5}


def test_catalog_describes_every_model_for_the_form(bridge):
    catalog = json.loads(bridge.catalog())
    assert catalog["version"] == pycorr.__version__
    ids = [m["id"] for m in catalog["models"]]
    assert ids == [m.id for m in pycorr.list_models()]
    for model in catalog["models"]:
        assert model["validation"]
        for spec in model["inputs"]:
            # Everything app.js reads from an input description
            for key in (
                "name",
                "type",
                "required",
                "default",
                "label",
                "unit",
                "minimum",
                "maximum",
                "above",
                "recommended",
                "choices",
            ):
                assert key in spec
            assert spec["type"] in ("number", "boolean", "choice")


def test_standard_conditions_run_every_model_cleanly(bridge):
    catalog = json.loads(bridge.catalog())
    standard = catalog["standard_conditions"]
    for model in pycorr.list_models():
        # A new model's required inputs need a standard value, or the page starts it blank.
        assert model.required_inputs() <= standard.keys(), model.id
        accepted = {k: v for k, v in standard.items() if k in model.input_names()}
        assert pycorr.predict(model.id, **accepted).warnings == (), model.id
    response = json.loads(bridge.compare(json.dumps(standard)))
    assert response["ok"] and not response["skipped"]


def test_run_returns_the_result(bridge):
    response = json.loads(bridge.run("dewaard-1991", json.dumps(BASE)))
    assert response["ok"]
    assert response["result"] == pycorr.predict("dewaard-1991", **BASE).to_dict()


def test_run_returns_errors_by_input(bridge):
    response = json.loads(bridge.run("dewaard-1991", json.dumps({**BASE, "pressure_bar": "ten"})))
    assert response == {"ok": False, "errors": {"pressure_bar": "must be a number"}}


def test_run_reports_other_failures_as_a_message(bridge):
    response = json.loads(bridge.run("nope", json.dumps(BASE)))
    assert not response["ok"] and "unknown model" in response["message"]


def test_compare_ignores_values_left_over_from_other_forms(bridge):
    inputs = {**BASE, "ph": 5.0, "wall_shear_stress_pa": 10, "not_an_input": 1}
    response = json.loads(bridge.compare(json.dumps(inputs)))
    assert response["ok"]
    assert set(response["results"]) == {"dewaard-1991", "norsok-m506"}
    assert response["skipped"]["dewaard-1995"] == (
        "Not run: needs liquid velocity and hydraulic diameter"
    )


def test_compare_reports_invalid_values(bridge):
    response = json.loads(bridge.compare(json.dumps({**BASE, "pressure_bar": -1})))
    assert response["ok"]  # each model reports it as a reason for skipping
    assert all(
        "total pressure must be greater than 0" in reason for reason in response["skipped"].values()
    )


FREECORP = {
    "temperature_c": 60,
    "pressure_bar": 10,
    "co2_mol_percent": 100,
    "velocity_m_s": 1,
    "diameter_m": 0.1,
    "ph": 5,
}


def test_catalog_says_which_models_have_polarization_curves(bridge):
    catalog = json.loads(bridge.catalog())
    flags = {m["id"]: m["polarization"] for m in catalog["models"]}
    assert flags["freecorp"] and not flags["dewaard-1991"]


def test_polarization_defaults_to_a_sweep_around_the_corrosion_potential(bridge):
    response = json.loads(bridge.polarization("freecorp", json.dumps(FREECORP), "{}"))
    assert response["ok"]
    result = response["result"]
    assert result == pycorr.polarization("freecorp", **FREECORP).to_dict()
    assert len(result["potentials_v"]) == bridge.SWEEP_POINTS


def test_polarization_takes_either_end_of_the_sweep(bridge):
    sweep = {"low_v": -0.9, "high_v": -0.2}
    result = json.loads(bridge.polarization("freecorp", json.dumps(FREECORP), json.dumps(sweep)))
    potentials = result["result"]["potentials_v"]
    assert potentials[0] == -0.9 and abs(potentials[-1] + 0.2) < 1e-12
    only_high = json.loads(
        bridge.polarization("freecorp", json.dumps(FREECORP), json.dumps({"high_v": -0.3}))
    )["result"]["potentials_v"]
    assert only_high[0] < -0.3 and abs(only_high[-1] + 0.3) < 1e-12


def test_polarization_reports_sweep_and_input_errors_by_field(bridge):
    def errors(inputs, sweep):
        return json.loads(bridge.polarization("freecorp", json.dumps(inputs), json.dumps(sweep)))

    assert errors(FREECORP, {"low_v": -0.2, "high_v": -0.5})["errors"] == {
        "high_v": "must be higher than the lowest potential"
    }
    assert errors(FREECORP, {"low_v": "x"})["errors"] == {"low_v": "must be a number"}
    assert errors(FREECORP, {"low_v": 9})["errors"] == {"low_v": "must be between -3 and 3"}
    # Below the default low end (0.7 V under the corrosion potential, about -1.18 V).
    assert "high_v" in errors(FREECORP, {"high_v": -2.0})["errors"]
    assert "pressure_bar" in errors({**FREECORP, "pressure_bar": -1}, {})["errors"]


def test_polarization_explains_models_without_curves(bridge):
    response = json.loads(bridge.polarization("dewaard-1991", json.dumps(BASE), "{}"))
    assert response == {"ok": False, "message": "dewaard-1991 has no polarization curves"}
