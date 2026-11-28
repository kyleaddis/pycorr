"""De Waard CO2 corrosion models for carbon steel.

Equation numbers refer to the papers named in each model's ``reference``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pycorr.core import CorrosionModel, InputError, Rate, param
from pycorr.registry import register
from pycorr.thermo import MAX_PRESSURE_BAR, co2_fugacity
from pycorr.units import TemperatureConverter

DWLM_1991 = "de Waard, Lotz & Milliams, Corrosion 47(12), 1991, p. 976"
DLD_1995 = "de Waard, Lotz & Dugstad, CORROSION/95, paper 128"


def _scale_factor(temperature_k: float, co2_bar: float, exponent: float = 0.6) -> float:
    """1991 Eq 4 (exponent 0.6, fugacity); 1995 Eq 13 (0.44, partial pressure). At most 1."""
    log_factor = 2400 / temperature_k - exponent * math.log10(co2_bar) - 6.7
    return float(10 ** min(0.0, log_factor))


def _scaling_temperature_c(fugacity: float) -> float | None:
    """1991 Eq 5: where the scale factor reaches 1 and the rate peaks.

    None when it does not exist, which happens below about 1e-11 bar of CO2.
    """
    denominator = 6.7 + 0.6 * math.log10(fugacity)
    return 2400 / denominator - 273.15 if denominator > 0 else None


@dataclass(frozen=True)
class CO2Inputs:
    """Conditions common to the De Waard models."""

    temperature_c: float = param("Temperature", "°C", above=0, maximum=150, recommended=(0, 140))
    pressure_bar: float = param(
        "Total pressure", "bar", above=0, maximum=MAX_PRESSURE_BAR, recommended=(0, 250)
    )
    co2_mol_percent: float = param("CO2 in gas", "mol%", above=0, maximum=100)


@register
class DeWaard1991(CorrosionModel):
    id = "dewaard-1991"
    name = "De Waard-Lotz-Milliams (1991)"
    description = (
        "A worst-case CO2 corrosion rate for carbon steel in water saturated with corrosion "
        "products, corrected for fugacity, protective scale and pH. It does not account for "
        "flow."
    )
    reference = DWLM_1991

    @dataclass(frozen=True)
    class Inputs(CO2Inputs):
        ph: float | None = param(
            "pH (leave blank to assume water saturated with FeCO3/Fe3O4, so no correction)",
            default=None,
            minimum=0,
            maximum=14,
        )
        apply_scale: bool = param(
            "Apply the protective scale factor (the paper advises against it for formation "
            "water, or for gas velocities above 20 m/s)",
            default=True,
        )

    def calculate(self, inputs: Any) -> Rate:
        t_c = inputs.temperature_c
        t_k = TemperatureConverter.celsius_to_kelvin(t_c)
        fugacity = co2_fugacity(t_c, inputs.pressure_bar, inputs.co2_mol_percent)
        base = 10 ** (5.8 - 1710 / t_k + 0.67 * math.log10(fugacity))  # Eq 1a
        scale = _scale_factor(t_k, fugacity) if inputs.apply_scale else 1.0
        co2_ph = 3.71 + 0.00417 * t_c - 0.5 * math.log10(fugacity)  # Eq 7
        saturation_ph = min(  # Eq 8: Fe3O4, FeCO3
            1.36 + 1307 / t_k - 0.17 * math.log10(fugacity),
            5.4 - 0.66 * math.log10(fugacity),
        )
        warnings = []
        if inputs.ph is None:
            ph_factor = 1.0
        elif scale < 1:
            ph_factor = 1.0  # p. 984: FpH is set to 1 when Fscale < 1
            warnings.append("The pH correction is not applied under protective scale")
        elif inputs.ph < saturation_ph:
            ph_factor = 10 ** (0.32 * (saturation_ph - inputs.ph))  # Eq 9
        else:
            ph_factor = 10 ** (-0.13 * (inputs.ph - saturation_ph) ** 1.6)  # Eq 10
            warnings.append(
                "The pH is above FeCO3/Fe3O4 saturation. The paper calls this correction "
                "doubtful, as it was derived for very low CO2 pressures"
            )
        components = {
            "co2_fugacity_bar": fugacity,
            "base_rate_mm_per_year": base,
            "scale_factor": scale,
            "co2_ph": co2_ph,
            "saturation_ph": saturation_ph,
            "ph_factor": ph_factor,
        }
        scaling_temperature = _scaling_temperature_c(fugacity)
        if scaling_temperature is None:
            warnings.append("CO2 fugacity is too low to give a scaling temperature")
        else:
            components["scaling_temperature_c"] = scaling_temperature
        return Rate(base * scale * ph_factor, components, tuple(warnings))


# Steel groups in the 1995 paper:
# (Vr constant, Vm constant, (Fc slope per %C, Fcr slope per %Cr) or None).
_STEELS_1995: dict[str, tuple[float, float, tuple[float, float] | None]] = {
    "st52": (4.93, 2.45, None),  # Eq 10: fitted to St-52 itself (0.18% C, 0.08% Cr)
    "normalised": (4.84, 2.8, (4.5, 2.3)),  # Eqs 15-18, baseline for 0% C and 0% Cr
    "quenched_tempered": (5.07, 2.7, (0.0, 1.4)),  # Eqs 19-22
}
_STEEL_NAMES = {
    "st52": "St-52",
    "normalised": "normalised",
    "quenched_tempered": "quenched and tempered",
}


@register
class DeWaard1995(CorrosionModel):
    id = "dewaard-1995"
    name = "De Waard-Lotz-Dugstad (1995)"
    description = (
        "CO2 corrosion of carbon steel without protective films, where the rate is limited by "
        "both reaction kinetics and mass transfer (flow). Fitted to IFE flow-loop data, with a "
        "standard deviation of 25%."
    )
    reference = DLD_1995

    @dataclass(frozen=True)
    class Inputs:
        # Recommended ranges are those of the fitted data (pp. 2-4).
        temperature_c: float = param(
            "Temperature", "°C", above=0, maximum=150, recommended=(20, 80)
        )
        pressure_bar: float = param("Total pressure", "bar", above=0, maximum=MAX_PRESSURE_BAR)
        co2_mol_percent: float = param("CO2 in gas", "mol%", above=0, maximum=100)
        # Hard limit: far above anything the paper covers (Figure 6 is plotted to 20 m/s).
        velocity_m_s: float = param(
            "Liquid velocity", "m/s", above=0, maximum=100, recommended=(3.1, 13)
        )
        diameter_m: float = param("Hydraulic diameter", "m", above=0)
        ph: float | None = param(
            "pH (leave blank to use pure water with dissolved CO2)",
            default=None,
            minimum=0,
            maximum=14,
        )
        steel: str = param(
            "Steel type (St-52 uses the paper's fit; the others are corrected for composition)",
            default="st52",
            choices=tuple(_STEELS_1995),
        )
        carbon_percent: float | None = param(
            "Carbon content (only used for normalised steel)",
            "wt%",
            default=None,
            minimum=0,
            maximum=2,
        )
        chromium_percent: float | None = param(
            "Chromium content", "wt%", default=None, minimum=0, maximum=13
        )
        apply_scale: bool = param("Apply the protective scale factor", default=True)

    def calculate(self, inputs: Any) -> Rate:
        t_c = inputs.temperature_c
        t_k = TemperatureConverter.celsius_to_kelvin(t_c)
        # The paper uses CO2 partial pressure throughout, not fugacity.
        p_co2 = inputs.pressure_bar * inputs.co2_mol_percent / 100
        vr_constant, vm_constant, composition = _STEELS_1995[inputs.steel]
        warnings = []
        unused = ["carbon_percent"] if composition and not composition[0] else []
        if composition is None:
            unused = ["carbon_percent", "chromium_percent"]
        steel_name = _STEEL_NAMES[inputs.steel]
        for name in unused:
            if getattr(inputs, name) is not None:
                element = name.removesuffix("_percent").capitalize()
                warnings.append(f"{element} content is ignored for {steel_name} steel")
        if composition is None:
            carbon_factor = chromium_factor = 1.0
        else:
            per_carbon, per_chromium = composition
            needed = {"chromium_percent": inputs.chromium_percent}
            if per_carbon:
                needed["carbon_percent"] = inputs.carbon_percent
            missing = [name for name, value in needed.items() if value is None]
            if missing:
                raise InputError({name: f"required for steel={inputs.steel}" for name in missing})
            carbon_factor = 1 + per_carbon * (inputs.carbon_percent or 0.0)  # Eq 18
            chromium_factor = 1 / (1 + per_chromium * inputs.chromium_percent)  # Eqs 17, 19
        co2_ph = 3.82 + 0.00384 * t_c - 0.5 * math.log10(p_co2)  # Eq 8
        ph = co2_ph if inputs.ph is None else inputs.ph
        reaction = carbon_factor * 10 ** (  # Eqs 10a, 15, 21
            vr_constant - 1119 / t_k + 0.58 * math.log10(p_co2) - 0.34 * (ph - co2_ph)
        )
        transfer = vm_constant * inputs.velocity_m_s**0.8 / inputs.diameter_m**0.2 * p_co2
        scale = _scale_factor(t_k, p_co2, 0.44) if inputs.apply_scale else 1.0
        rate = reaction * transfer / (reaction + transfer)  # Eq 2: 1/V = 1/Vr + 1/Vm
        if p_co2 > 6.5:
            warnings.append(
                "CO2 partial pressures above 6.5 bar were left out of the fit, and the paper "
                "reports that the model over-predicts there"
            )
        return Rate(
            rate * chromium_factor * scale,
            {
                "co2_partial_pressure_bar": p_co2,
                "co2_ph": co2_ph,
                "reaction_rate_mm_per_year": reaction,
                "mass_transfer_rate_mm_per_year": transfer,
                "carbon_factor": carbon_factor,
                "chromium_factor": chromium_factor,
                "scale_factor": scale,
            },
            tuple(warnings),
        )
