"""The interface between the web page and pycorr, run inside Pyodide.

Every function takes and returns JSON text, so no Python objects leak into
JavaScript (where they would need explicit freeing) and the module can be
tested with ordinary pytest.
"""

from __future__ import annotations

import json
import math
from typing import Any

import pycorr
from pycorr.validation import coverage, validate

# What the page's fields start with, and what its "Standard conditions" button
# restores: one pipeline case every model can run on, inside every recommended
# range. Inputs with a model default are left out, and so is co2_fugacity_bar,
# which would override the pressure and CO2 content. A test checks that every
# required input is here.
STANDARD_CONDITIONS = {
    "temperature_c": 60,
    "pressure_bar": 10,
    "co2_mol_percent": 10,
    "velocity_m_s": 4,
    "diameter_m": 0.1,
    "ph": 5,
    "wall_shear_stress_pa": 30,  # about what 4 m/s gives in a 0.1 m pipe
}


def _dump(value: Any) -> str:
    return json.dumps(value, allow_nan=False)


def catalog() -> str:
    """Every model's description and validation status, for building the page."""
    status = coverage(validate())
    models = [
        {**model.describe(), "validation": status[model.id]} for model in pycorr.list_models()
    ]
    return _dump(
        {
            "version": pycorr.__version__,
            "models": models,
            "standard_conditions": STANDARD_CONDITIONS,
        }
    )


def run(model_id: str, inputs_json: str) -> str:
    """Run one model.

    Returns ``{"ok": true, "result": ...}``, ``{"ok": false, "errors": {input: problem}}``
    for invalid inputs, or ``{"ok": false, "message": ...}`` for anything else.
    """
    try:
        result = pycorr.predict(model_id, **json.loads(inputs_json))
    except pycorr.InputError as error:
        return _dump({"ok": False, "errors": error.errors})
    except (pycorr.UnknownModelError, ArithmeticError, ValueError) as error:
        return _dump({"ok": False, "message": str(error)})
    return _dump({"ok": True, "result": result.to_dict()})


def compare(inputs_json: str) -> str:
    """Run every model that has the inputs it needs.

    Returns ``{"ok": true, "results": {id: result}, "skipped": {id: reason}}``.
    Inputs that no model uses are dropped first: the page keeps values from
    every model's form, and leftovers are expected rather than typos.
    """
    inputs = json.loads(inputs_json)
    known = set().union(*(model.input_names() for model in pycorr.list_models()))
    try:
        comparison = pycorr.compare(**{k: v for k, v in inputs.items() if k in known})
    except pycorr.InputError as error:
        return _dump({"ok": False, "errors": error.errors})
    return _dump(
        {
            "ok": True,
            "results": {k: v.to_dict() for k, v in comparison.results.items()},
            "skipped": comparison.skipped,
        }
    )


SWEEP_POINTS = 201


def polarization(model_id: str, inputs_json: str, sweep_json: str) -> str:
    """Polarization curves from ``low_v`` to ``high_v`` (V vs SHE, either optional).

    A missing end defaults to the model's own range around the corrosion
    potential. Returns ``{"ok": true, "result": ...}`` or errors as ``run`` does;
    sweep problems are reported under ``low_v`` and ``high_v``.
    """
    inputs = json.loads(inputs_json)
    sweep = json.loads(sweep_json)
    errors = {}
    ends: dict[str, float] = {}
    for name in ("low_v", "high_v"):
        value = sweep.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors[name] = "must be a number"
        elif not math.isfinite(value) or not -3 <= value <= 3:
            errors[name] = "must be between -3 and 3"
        else:
            ends[name] = float(value)
    if not errors and ends.get("low_v", -math.inf) >= ends.get("high_v", math.inf):
        errors["high_v"] = "must be more than the lowest potential"
    try:
        if errors:
            raise pycorr.InputError(errors)
        curves = pycorr.polarization(model_id, None, **inputs)
        if ends:
            low = ends.get("low_v", curves.potentials_v[0])
            high = ends.get("high_v", curves.potentials_v[-1])
            if low >= high:
                which = "low_v" if "low_v" in ends else "high_v"
                raise pycorr.InputError({which: "leaves no range around the default end"})
            step = (high - low) / (SWEEP_POINTS - 1)
            potentials = [low + k * step for k in range(SWEEP_POINTS)]
            curves = pycorr.polarization(model_id, potentials, **inputs)
    except pycorr.InputError as error:
        return _dump({"ok": False, "errors": error.errors})
    except (pycorr.UnknownModelError, NotImplementedError, ArithmeticError, ValueError) as error:
        return _dump({"ok": False, "message": str(error)})
    return _dump({"ok": True, "result": curves.to_dict()})
