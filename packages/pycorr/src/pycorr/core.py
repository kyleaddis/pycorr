"""Building blocks shared by every corrosion model."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import MISSING, asdict, dataclass, field, fields, replace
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


@dataclass(frozen=True)
class Polarization:
    """Current density of each electrode reaction against potential (an Evans diagram).

    Every current is a magnitude in A/m² (never negative), at each of
    ``potentials_v``. Names end in ``_a_m2``, like a result's components.
    """

    potentials_v: tuple[float, ...]
    cathodic: Mapping[str, tuple[float, ...]]
    anodic: Mapping[str, tuple[float, ...]]
    corrosion_potential_v: float
    corrosion_current_a_m2: float
    reference_electrode: str = "SHE"
    warnings: tuple[str, ...] = ()

    @property
    def total_cathodic(self) -> tuple[float, ...]:
        return tuple(map(sum, zip(*self.cathodic.values(), strict=True)))

    @property
    def total_anodic(self) -> tuple[float, ...]:
        return tuple(map(sum, zip(*self.anodic.values(), strict=True)))

    @property
    def net(self) -> tuple[float, ...]:
        """Anodic minus cathodic: what a potentiodynamic sweep measures (signed)."""
        return tuple(a - c for a, c in zip(self.total_anodic, self.total_cathodic, strict=True))

    def to_dict(self) -> dict[str, Any]:
        """JSON-serializable form, with the totals and the net current."""
        return {
            "potentials_v": list(self.potentials_v),
            "cathodic": {k: list(v) for k, v in self.cathodic.items()},
            "anodic": {k: list(v) for k, v in self.anodic.items()},
            "total_cathodic_a_m2": list(self.total_cathodic),
            "total_anodic_a_m2": list(self.total_anodic),
            "net_a_m2": list(self.net),
            "corrosion_potential_v": self.corrosion_potential_v,
            "corrosion_current_a_m2": self.corrosion_current_a_m2,
            "reference_electrode": self.reference_electrode,
            "warnings": list(self.warnings),
        }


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

    def polarization_curves(self, inputs: Any, potentials: Sequence[float] | None) -> Polarization:
        """Override in models built from electrode kinetics; see ``polarization``.

        ``potentials`` (V vs the model's reference electrode) may be None, for
        the model's own range around the corrosion potential.
        """
        raise NotImplementedError(f"{self.id} has no polarization curves")

    @classmethod
    def has_polarization(cls) -> bool:
        return cls.polarization_curves is not CorrosionModel.polarization_curves

    def polarization(
        self, potentials: Sequence[float] | None = None, **inputs: Any
    ) -> Polarization:
        """Validate inputs and return each reaction's current against potential."""
        if not self.has_polarization():
            raise NotImplementedError(f"{self.id} has no polarization curves")
        if potentials is not None:
            potentials = [float(e) for e in potentials]
            if not potentials or not all(math.isfinite(e) for e in potentials):
                raise InputError({"potentials": "must be one or more finite numbers"})
        values, warnings = self._validate(inputs)
        curves = self.polarization_curves(self.Inputs(**values), potentials)
        return replace(curves, warnings=(*warnings, *curves.warnings))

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
        ``polarization`` says whether the model can give polarization curves.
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
            "polarization": cls.has_polarization(),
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
                name = f.metadata["label"].split(" (")[0]  # without the explanation
                unit = f" {f.metadata['unit']}" if f.metadata["unit"] else ""
                warnings.append(
                    f"{name} of {value:g}{unit} is outside the recommended range of "
                    f"{low:g} to {high:g}{unit}"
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
