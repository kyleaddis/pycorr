"""NORSOK M-506 CO2 corrosion rate model (Rev. 2, June 2005).

Section 5.2, Eqs 1-3 and Tables 1-2. The standard was not available to us. The
coefficients are as implemented in Equinor's NeqSim (NorsokM506Rev2, Apache-2.0),
which agrees with three other open implementations. Every pH-function breakpoint
joins up to within 0.005, which is checked in the tests.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pycorr.core import CorrosionModel, InputError, Rate, param
from pycorr.registry import register
from pycorr.thermo import MAX_PRESSURE_BAR, co2_fugacity

PhFunction = Callable[[float], float]


def _poly(*coefficients: float) -> PhFunction:
    return lambda ph: float(sum(c * ph**n for n, c in enumerate(coefficients)))


def _exp(a: float, b: float) -> PhFunction:
    return lambda ph: float(a * math.exp(b * ph))


@dataclass(frozen=True)
class Knot:
    """One row of Table 1 with its pH function from Table 2."""

    temperature_c: float
    kt: float
    fugacity_exponent: float
    shear_applies: bool
    # (upper pH bound, function); the last bound is None. A pH equal to a
    # bound uses the next piece.
    ph_pieces: Sequence[tuple[float | None, PhFunction]]

    def ph_factor(self, ph: float) -> float:
        for bound, function in self.ph_pieces:
            if bound is None or ph < bound:
                return function(ph)
        raise AssertionError("unreachable: the last piece is unbounded")


_LOW = _poly(2.0676, -0.2309)  # 5-40 °C below pH 4.6

KNOTS = (
    Knot(5, 0.42, 0.36, False, [(4.6, _LOW), (None, _poly(4.342, -1.051, 0.0708))]),
    Knot(15, 1.59, 0.36, True, [(4.6, _LOW), (None, _poly(4.986, -1.191, 0.0708))]),
    Knot(20, 4.762, 0.62, True, [(4.6, _LOW), (None, _poly(5.1885, -1.2353, 0.0708))]),
    Knot(40, 8.927, 0.62, True, [(4.6, _LOW), (None, _poly(5.1885, -1.2353, 0.0708))]),
    Knot(
        60,
        10.695,
        0.62,
        True,
        [(4.6, _poly(1.836, -0.1818)), (None, _poly(15.444, -6.1291, 0.8204, -0.0371))],
    ),
    Knot(80, 9.949, 0.62, True, [(4.6, _poly(2.6727, -0.3636)), (None, _exp(331.68, -1.2618))]),
    Knot(
        90,
        6.250,
        0.62,
        True,
        [
            (4.57, _poly(3.1355, -0.4673)),
            (5.62, _exp(21254, -2.1811)),
            (None, _poly(0.4014, -0.0538)),
        ],
    ),
    Knot(
        120,
        7.770,
        0.62,
        True,
        [
            (4.3, _poly(1.5375, -0.125)),
            (5.0, _poly(5.9757, -1.157)),
            (None, _poly(0.546125, -0.071225)),
        ],
    ),
    Knot(
        150,
        5.203,
        0.62,
        True,
        [(3.8, _poly(1.0)), (5.0, _poly(17.634, -7.0945, 0.715)), (None, _poly(0.037))],
    ),
)


@register
class NorsokM506(CorrosionModel):
    id = "norsok-m506"
    name = "NORSOK M-506 (Rev. 2, 2005)"
    description = (
        "An empirical CO2 corrosion rate for water-wet carbon steel, fitted to IFE flow-loop "
        "data. It depends on temperature, CO2 fugacity, in-situ pH and wall shear stress. "
        "Not valid above 0.5 bar of H2S, or when pCO2/pH2S is below 20."
    )
    reference = (
        "NORSOK M-506 Rev. 2 (2005); coefficients as implemented in NeqSim (Equinor, Apache-2.0)"
    )

    @dataclass(frozen=True)
    class Inputs:
        temperature_c: float = param("Temperature", "°C", minimum=5, maximum=150)
        ph: float = param("In-situ pH", minimum=3.5, maximum=6.5)
        wall_shear_stress_pa: float = param(
            "Wall shear stress", "Pa", above=0, recommended=(1, 150)
        )
        pressure_bar: float | None = param(
            "Total pressure", "bar", default=None, above=0, maximum=MAX_PRESSURE_BAR
        )
        co2_mol_percent: float | None = param(
            "CO2 in gas", "mol%", default=None, above=0, maximum=100
        )
        co2_fugacity_bar: float | None = param(
            "CO2 fugacity (if given, used instead of total pressure and CO2 content)",
            "bar",
            default=None,
            above=0,
            maximum=MAX_PRESSURE_BAR,
        )

    def calculate(self, inputs: Any) -> Rate:
        fugacity = inputs.co2_fugacity_bar
        warnings = []
        if fugacity is not None:
            ignored = [
                label
                for name, label in (
                    ("pressure_bar", "total pressure"),
                    ("co2_mol_percent", "CO2 content"),
                )
                if getattr(inputs, name) is not None
            ]
            if ignored:
                warnings.append(
                    f"CO2 fugacity was given, so {' and '.join(ignored)} "
                    f"{'were' if len(ignored) > 1 else 'was'} ignored"
                )
        if fugacity is None:
            if inputs.pressure_bar is None or inputs.co2_mol_percent is None:
                missing = [
                    name
                    for name in ("pressure_bar", "co2_mol_percent")
                    if getattr(inputs, name) is None
                ]
                raise InputError(
                    {name: "required unless CO2 fugacity is given" for name in missing}
                )
            fugacity = co2_fugacity(
                inputs.temperature_c, inputs.pressure_bar, inputs.co2_mol_percent
            )
        if not 0.1 <= fugacity <= 10:
            warnings.append(
                f"CO2 fugacity of {fugacity:.3g} bar is outside the standard's range "
                "of 0.1 to 10 bar"
            )
        # Eq 1 shear term; not used at 5 °C (Eq 3).
        shear = (inputs.wall_shear_stress_pa / 19) ** (0.146 + 0.0324 * math.log10(fugacity))
        upper = next(i for i, k in enumerate(KNOTS) if k.temperature_c >= inputs.temperature_c)
        lower = max(upper - 1, 0) if KNOTS[upper].temperature_c > inputs.temperature_c else upper

        def knot_rate(knot: Knot) -> float:
            shear_term = shear if knot.shear_applies else 1.0
            factor = knot.ph_factor(inputs.ph)
            return float(knot.kt * fugacity**knot.fugacity_exponent * shear_term * factor)

        low, high = KNOTS[lower], KNOTS[upper]
        # Between rows of Table 1, interpolate the complete rates linearly.
        span = high.temperature_c - low.temperature_c
        weight = 0.0 if span == 0 else (inputs.temperature_c - low.temperature_c) / span
        rate = knot_rate(low) + weight * (knot_rate(high) - knot_rate(low))
        return Rate(
            rate,
            {
                "co2_fugacity_bar": fugacity,
                "shear_factor": shear,
                "lower_table_temperature_c": low.temperature_c,
                "upper_table_temperature_c": high.temperature_c,
                "ph_factor_lower": low.ph_factor(inputs.ph),
                "ph_factor_upper": high.ph_factor(inputs.ph),
            },
            tuple(warnings),
        )
