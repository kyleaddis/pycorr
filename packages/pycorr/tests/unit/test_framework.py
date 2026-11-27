import json
import math
from dataclasses import dataclass

import pytest

from pycorr import (
    CorrosionModel,
    InputError,
    UnknownModelError,
    compare,
    get_model,
    list_models,
    param,
    predict,
    register,
    registry,
)
from pycorr.cli import main
from pycorr.core import Rate

BASE = {"temperature_c": 25, "pressure_bar": 1.0, "co2_mol_percent": 100.0}


class Constant(CorrosionModel):
    id = "constant"
    name = "Constant"

    @dataclass(frozen=True)
    class Inputs:
        constant_rate: float = param("Rate", "mm/year", minimum=0)

    def calculate(self, inputs):
        return Rate(inputs.constant_rate)


@pytest.fixture
def clean_registry(monkeypatch):
    list_models()
    monkeypatch.setattr(registry, "_models", dict(registry._models))


def test_custom_model_works_everywhere(clean_registry):
    register(Constant)
    assert predict("constant", constant_rate=2).rate_mm_per_year == 2
    assert "constant" in [m.id for m in list_models()]
    assert compare(**BASE, constant_rate=2).results.keys() == {"constant", "dewaard-1991"}


def test_plugin_entry_point(clean_registry, monkeypatch):
    class EntryPoint:
        def load(self):
            return Constant

    monkeypatch.setattr(registry, "entry_points", lambda group: [EntryPoint()])
    monkeypatch.setattr(registry, "_loaded", False)
    assert isinstance(get_model("constant"), Constant)


def test_register_rejects_duplicates_and_incomplete_models(clean_registry):
    class Duplicate(Constant):
        id = "dewaard-1991"

    class Incomplete(CorrosionModel):
        id = "incomplete"

    with pytest.raises(ValueError, match="already used"):
        register(Duplicate)
    with pytest.raises(TypeError, match="must define"):
        register(Incomplete)


@pytest.mark.parametrize(
    "changes, bad",
    [
        ({"temperature_c": None}, "temperature_c"),
        ({"temperature_c": float("nan")}, "temperature_c"),
        ({"temperature_c": "25"}, "temperature_c"),
        ({"pressure_bar": 0}, "pressure_bar"),
        ({"co2_mol_percent": 101}, "co2_mol_percent"),
        ({"ph": True}, "ph"),
        ({"apply_scale": 1.0}, "apply_scale"),
        ({"tempurature": 1}, "tempurature"),
    ],
)
def test_invalid_inputs(changes, bad):
    with pytest.raises(InputError) as error:
        predict("dewaard-1991", **{**BASE, **changes})
    assert set(error.value.errors) == {bad}


def test_compare_skips_models_missing_inputs_but_rejects_typos():
    comparison = compare(**BASE)
    assert set(comparison.results) == {"dewaard-1991"}
    assert "velocity_m_s" in comparison.skipped["dewaard-1995"]
    with pytest.raises(InputError):
        compare(**BASE, velocty=1)


def test_unknown_model():
    with pytest.raises(UnknownModelError, match="available"):
        get_model("nope")


def test_describe_gives_each_input_a_type():
    types = {i["name"]: i["type"] for i in get_model("dewaard-1995").describe()["inputs"]}
    assert types["temperature_c"] == "number"
    assert types["apply_scale"] == "boolean"
    assert types["steel"] == "choice"
    assert types["ph"] == "number"  # float | None


def test_every_model_is_json_serializable():
    for model in list_models():
        assert json.loads(json.dumps(model.describe()))["id"] == model.id
        assert model.reference
    result = predict("dewaard-1991", **BASE)
    data = json.loads(json.dumps(result.to_dict()))
    assert data["rate_mpy"] == pytest.approx(result.rate_mm_per_year / 0.0254)


def test_cli(capsys):
    args = [f"{k}={v}" for k, v in BASE.items()]
    assert main(["list"]) == 0
    assert "dewaard-1995" in capsys.readouterr().out
    assert main(["run", "dewaard-1991", "--json", *args, "apply_scale=true"]) == 0
    assert json.loads(capsys.readouterr().out)["model_id"] == "dewaard-1991"
    assert main(["compare", *args]) == 0
    assert "skipped" in capsys.readouterr().out
    assert main(["describe", "dewaard-1995"]) == 0
    assert main(["run", "nope", *args]) == 2
    assert main(["run", "dewaard-1991", *args, "ph=abc"]) == 2
    assert "must be a number" in capsys.readouterr().err


class Exploding(CorrosionModel):
    """Stands in for a model whose arithmetic overflows."""

    id = "exploding"
    name = "Exploding"

    @dataclass(frozen=True)
    class Inputs:
        temperature_c: float = param("Temperature", "°C")

    def calculate(self, inputs):
        return Rate(math.inf)


def test_compare_skips_a_model_that_fails_numerically(clean_registry):
    register(Exploding)
    comparison = compare(**BASE)
    assert "invalid rate" in comparison.skipped["exploding"]
    assert "dewaard-1991" in comparison.results


def test_cli_reports_numerical_failure_without_traceback(clean_registry, capsys):
    register(Exploding)
    assert main(["run", "exploding", "temperature_c=25"]) == 2
    assert capsys.readouterr().err.startswith("error: exploding produced an invalid rate")


def test_cli_rejects_repeated_inputs_and_keeps_choices_as_text(capsys):
    args = [f"{k}={v}" for k, v in BASE.items()]
    assert main(["run", "dewaard-1991", *args, "temperature_c=60"]) == 2
    assert "more than once" in capsys.readouterr().err

    class Numbered(Constant):
        id = "numbered"

        @dataclass(frozen=True)
        class Inputs:
            grade: str = param("Grade", choices=("1", "2"))

        def calculate(self, inputs):
            return Rate(float(inputs.grade))

    original = dict(registry._models)
    try:
        list_models()
        register(Numbered)
        assert main(["run", "numbered", "grade=2"]) == 0
        assert "2.000 mm/year" in capsys.readouterr().out
    finally:
        registry._models.clear()
        registry._models.update(original)


def test_velocity_is_limited_to_100_m_s():
    inputs = {**BASE, "diameter_m": 0.1}
    assert predict("dewaard-1995", **inputs, velocity_m_s=100).rate_mm_per_year > 0
    with pytest.raises(InputError) as error:
        predict("dewaard-1995", **inputs, velocity_m_s=100.1)
    assert set(error.value.errors) == {"velocity_m_s"}


def test_boolean_inputs_are_recognised_by_type():
    class Flags(CorrosionModel):
        id = "flags"
        name = "Flags"

        @dataclass(frozen=True)
        class Inputs:
            wet: bool = param("Wet")
            dry: bool | None = param("Dry", default=None)

        def calculate(self, inputs):
            return Rate(1.0 if inputs.wet else 0.0)

    assert Flags().predict(wet=True).rate_mm_per_year == 1.0
    assert Flags().predict(wet=False, dry=True).rate_mm_per_year == 0.0
    with pytest.raises(InputError) as error:
        Flags().predict(wet=1)
    assert set(error.value.errors) == {"wet"}


def test_input_error_survives_pickling():
    import pickle

    error = pickle.loads(pickle.dumps(InputError({"a": "b"})))
    assert error.errors == {"a": "b"} and str(error) == "a: b"


@pytest.mark.parametrize("model", ["dewaard-1991", "dewaard-1995", "norsok-m506"])
def test_pressure_is_limited_to_1000_bar(model):
    inputs = {**BASE, "velocity_m_s": 5, "diameter_m": 0.1, "ph": 5.0, "wall_shear_stress_pa": 10}
    accepted = {k: v for k, v in inputs.items() if k in get_model(model).input_names()}
    assert predict(model, **{**accepted, "pressure_bar": 1000}).rate_mm_per_year > 0
    with pytest.raises(InputError) as error:
        predict(model, **{**accepted, "pressure_bar": 1000.1})
    assert set(error.value.errors) == {"pressure_bar"}


def test_norsok_fugacity_is_limited_too():
    inputs = {"temperature_c": 60, "ph": 5.0, "wall_shear_stress_pa": 10}
    with pytest.raises(InputError):
        predict("norsok-m506", **inputs, co2_fugacity_bar=1001)


def test_polarization_is_optional_and_described():
    from pycorr import polarization

    described = {m.id: m.describe()["polarization"] for m in list_models()}
    assert described["freecorp"] is True
    assert described["dewaard-1991"] is False
    with pytest.raises(NotImplementedError, match="dewaard-1991 has no polarization curves"):
        polarization("dewaard-1991", **BASE)
