"""pycorr: corrosion-rate prediction with pluggable models."""

from pycorr.core import CorrosionModel, CorrosionResult, InputError, Polarization, param
from pycorr.registry import (
    Comparison,
    UnknownModelError,
    compare,
    get_model,
    list_models,
    polarization,
    predict,
    register,
)

__version__ = "0.2.0"

__all__ = [
    "Comparison",
    "CorrosionModel",
    "CorrosionResult",
    "InputError",
    "UnknownModelError",
    "compare",
    "get_model",
    "list_models",
    "Polarization",
    "param",
    "polarization",
    "predict",
    "register",
]
