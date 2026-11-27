"""Finding, registering and running models."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, TypeVar

from pycorr.core import CorrosionModel, CorrosionResult, InputError, Polarization

ENTRY_POINT_GROUP = "pycorr.models"

_models: dict[str, type[CorrosionModel]] = {}
_loaded = False
M = TypeVar("M", bound=type[CorrosionModel])


class UnknownModelError(LookupError):
    """No model is registered under the requested id."""


def register(cls: M) -> M:
    """Class decorator that makes a model available by its ``id``."""
    for attribute in ("id", "name", "Inputs"):
        if not hasattr(cls, attribute):
            raise TypeError(f"{cls.__name__} must define '{attribute}'")
    existing = _models.get(cls.id)
    if existing is not None and existing is not cls:
        raise ValueError(f"model id '{cls.id}' is already used by {existing.__name__}")
    _models[cls.id] = cls
    return cls


def _load() -> None:
    """Import every module in pycorr.models, then any installed plugins."""
    global _loaded
    if _loaded:
        return
    package = importlib.import_module("pycorr.models")
    for module in pkgutil.iter_modules(package.__path__, "pycorr.models."):
        importlib.import_module(module.name)
    for entry_point in entry_points(group=ENTRY_POINT_GROUP):
        register(entry_point.load())
    _loaded = True


def list_models() -> list[type[CorrosionModel]]:
    """All registered models, ordered by id."""
    _load()
    return [_models[key] for key in sorted(_models)]


def get_model(model_id: str) -> CorrosionModel:
    """An instance of the model registered under ``model_id``."""
    _load()
    try:
        return _models[model_id]()
    except KeyError:
        known = ", ".join(sorted(_models))
        raise UnknownModelError(f"unknown model '{model_id}' (available: {known})") from None


def predict(model_id: str, **inputs: Any) -> CorrosionResult:
    """Run one model."""
    return get_model(model_id).predict(**inputs)


def polarization(
    model_id: str, potentials: Sequence[float] | None = None, **inputs: Any
) -> Polarization:
    """Each electrode reaction's current against potential, for models that have them.

    Raises NotImplementedError for models without electrode kinetics.
    """
    return get_model(model_id).polarization(potentials, **inputs)


@dataclass(frozen=True)
class Comparison:
    """Results by model id, plus the reason each other model was skipped."""

    results: dict[str, CorrosionResult]
    skipped: dict[str, str]


def compare(model_ids: Iterable[str] | None = None, **inputs: Any) -> Comparison:
    """Run several models (default: all) on the same conditions.

    Each model receives only the inputs it uses. Models that cannot run on
    these conditions, or fail numerically, are reported in ``skipped``. An input that no selected
    model uses is an error, since it is probably a typo.
    """
    ids = [m.id for m in list_models()] if model_ids is None else list(model_ids)
    models = [get_model(model_id) for model_id in ids]
    known = set().union(*(m.input_names() for m in models))
    if unknown := inputs.keys() - known:
        raise InputError({name: "unknown input" for name in unknown})
    results: dict[str, CorrosionResult] = {}
    skipped: dict[str, str] = {}
    for model in models:
        accepted = {k: v for k, v in inputs.items() if k in model.input_names()}
        try:
            results[model.id] = model.predict(**accepted)
        except (InputError, ArithmeticError) as error:
            skipped[model.id] = str(error)
    return Comparison(results, skipped)
