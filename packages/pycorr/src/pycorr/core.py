"""Building blocks shared by every corrosion model."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import MISSING, asdict, dataclass, field, fields
from types import UnionType
from typing import Any, ClassVar, Union, get_args, get_origin, get_type_hints

from pycorr.units import mm_per_year_to_mpy


class InputError(ValueError):
    """Invalid model inputs. ``errors`` maps each input name to its problem."""

    def __init__(self, errors: Mapping[str, str]) -> None:
        self.errors = dict(errors)
        super().__init__("; ".join(f"{k}: {v}" for k, v in self.errors.items()))

    def __reduce__(self) -> tuple[type[InputError], tuple[dict[str, str]]]:
        # Lets the error cross process boundaries (pickle), e.g. in a worker pool.
        return (InputError, (self.errors,))


def _is_bool(hint: Any) -> bool:
    """True for ``bool`` and ``bool | None``."""
    if hint is bool:
        return True
    return get_origin(hint) in (Union, UnionType) and bool in get_args(hint)


def param(
    label: str,
    unit: str = "",
    *,
    default: Any = MISSING,
    minimum: float | None = None,
    maximum: float | None = None,
    above: float | None = None,
    recommended: tuple[float, float] | None = None,
    choices: tuple[str, ...] | None = None,
) -> Any:
    """Declare one input of a model, as a field of its ``Inputs`` dataclass.

    ``minimum``/``maximum`` (inclusive) and ``above`` (exclusive) are hard
    limits that raise :class:`InputError`. Values outside ``recommended``
    still calculate, but add a warning to the result. ``choices`` makes the
    input a string that must be one of those values.
    """
    metadata = {
        "label": label,
        "unit": unit,
        "minimum": minimum,
        "maximum": maximum,
        "above": above,
        "recommended": recommended,
        "choices": choices,
    }
    return field(default=default, metadata=metadata, kw_only=True)


@dataclass(frozen=True)
class CorrosionResult:
    """A predicted corrosion rate and the intermediate values behind it."""

    model_id: str
    rate_mm_per_year: float
    components: Mapping[str, float] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @property
    def rate_mpy(self) -> float:
        """Rate in mils (thousandths of an inch) per year."""
        return mm_per_year_to_mpy(self.rate_mm_per_year)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serializable form."""
        return {**asdict(self), "warnings": list(self.warnings), "rate_mpy": self.rate_mpy}


@dataclass(frozen=True)
class Rate:
    """What a model's ``calculate`` returns."""

    mm_per_year: float
    components: Mapping[str, float] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


class CorrosionModel(ABC):
    """Base class for all models. See "Adding a model" in the README."""

    id: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str] = ""
    reference: ClassVar[str] = ""
    Inputs: ClassVar[type]

    @abstractmethod
    def calculate(self, inputs: Any) -> Rate:
        """Compute the rate from a validated instance of ``Inputs``."""

    def predict(self, **inputs: Any) -> CorrosionResult:
        """Validate inputs, calculate, and return the result."""
        values, warnings = self._validate(inputs)
        rate = self.calculate(self.Inputs(**values))
        if not math.isfinite(rate.mm_per_year) or rate.mm_per_year < 0:
            raise ArithmeticError(f"{self.id} produced an invalid rate: {rate.mm_per_year}")
        return CorrosionResult(
            model_id=self.id,
            rate_mm_per_year=rate.mm_per_year,
            components=dict(rate.components),
            warnings=(*warnings, *rate.warnings),
        )

    @classmethod
    def input_names(cls) -> set[str]:
        return {f.name for f in fields(cls.Inputs)}

    @classmethod
    def required_inputs(cls) -> set[str]:
        return {f.name for f in fields(cls.Inputs) if f.default is MISSING}

    @classmethod
    def describe(cls) -> dict[str, Any]:
        """JSON-serializable description, enough to render an input form.

        Each input has a ``type``: "number", "boolean" or "choice".
        """
        hints = get_type_hints(cls.Inputs)

        def kind(f: Any) -> str:
            if f.metadata.get("choices"):
                return "choice"
            return "boolean" if _is_bool(hints[f.name]) else "number"

        return {
            "id": cls.id,
            "name": cls.name,
            "description": cls.description,
            "reference": cls.reference,
            "inputs": [
                {
                    "name": f.name,
                    "type": kind(f),
                    "required": f.default is MISSING,
                    "default": None if f.default is MISSING else f.default,
                    **{
                        key: list(value) if isinstance(value, tuple) else value
                        for key, value in f.metadata.items()
                    },
                }
                for f in fields(cls.Inputs)
            ],
        }

    @classmethod
    def _validate(cls, inputs: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
        errors = {name: "unknown input" for name in inputs.keys() - cls.input_names()}
        values: dict[str, Any] = {}
        warnings: list[str] = []
        hints = get_type_hints(cls.Inputs)
        for f in fields(cls.Inputs):
            value = inputs.get(f.name)
            if value is None:
                if f.default is MISSING:
                    errors[f.name] = "required"
                continue  # otherwise the dataclass default applies
            choices = f.metadata.get("choices")
            if choices:
                if value not in choices:
                    errors[f.name] = f"must be one of: {', '.join(choices)}"
                else:
                    values[f.name] = value
                continue
            if _is_bool(hints[f.name]):
                if not isinstance(value, bool):
                    errors[f.name] = "must be true or false"
                else:
                    values[f.name] = value
                continue
            problem = _check_number(value, f.metadata)
            if problem:
                errors[f.name] = problem
                continue
            values[f.name] = float(value)
            recommended = f.metadata.get("recommended")
            if recommended and not recommended[0] <= value <= recommended[1]:
                low, high = recommended
                warnings.append(
                    f"{f.name}={value:g} is outside the recommended range {low:g} to {high:g}"
                )
        if errors:
            raise InputError(errors)
        return values, warnings


def _check_number(value: Any, limits: Mapping[str, Any]) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "must be a number"
    if not math.isfinite(value):
        return "must be finite"
    minimum, maximum, above = (limits.get(k) for k in ("minimum", "maximum", "above"))
    if above is not None and value <= above:
        return f"must be greater than {above:g}"
    if minimum is not None and value < minimum:
        return f"must be at least {minimum:g}"
    if maximum is not None and value > maximum:
        return f"must be at most {maximum:g}"
    return None
