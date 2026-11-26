"""pycorr: corrosion-rate prediction with pluggable models."""

from pycorr.core import CorrosionModel, CorrosionResult, InputError, param
from pycorr.registry import (
    Comparison,
    UnknownModelError,
    compare,
    get_model,
    list_models,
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
    "param",
    "predict",
    "register",
]
