"""The interface between the web page and pycorr, run inside Pyodide.

Every function takes and returns JSON text, so no Python objects leak into
JavaScript (where they would need explicit freeing) and the module can be
tested with ordinary pytest.
"""

from __future__ import annotations

import json
from typing import Any

import pycorr
from pycorr.validation import coverage, validate


def _dump(value: Any) -> str:
    return json.dumps(value, allow_nan=False)


def catalog() -> str:
    """Every model's description and validation status, for building the page."""
    status = coverage(validate())
    models = [
        {**model.describe(), "validation": status[model.id]} for model in pycorr.list_models()
    ]
    return _dump({"version": pycorr.__version__, "models": models})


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
