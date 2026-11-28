"""FREECORP 2.0 steady-state electrochemical model for aqueous CO2 (Ohio University ICMT).

Written from the published equations, not from FREECORP's code (which is
GPL-licensed; none of it is used here, so this module is Apache-2.0 like the
rest of pycorr). FREECORP is a trademark of Ohio University; pycorr is not
affiliated with or endorsed by Ohio University or its ICMT. Sources:

* Nesic, Zheng, Jing, Navabzadeh Esmaeely & Ma, "FREECORP 2.0: Theoretical
  Background and Verification", ICMT, Ohio University, 2018: Eqs 11-16 (water
  chemistry), 34-46 (H+ and H2O reduction, mass transfer), 57-68 (H2CO3
  reduction, iron dissolution, mixed potential); with H2S, Eqs 19-28 (water
  chemistry), 69-77 (H2S reduction, H2O reduction slowed by H2S), 82-84 (iron
  dissolution through adsorbed HS-) and section 3.4.1 (H2CO3 reduction slowed
  by H2S).
* Nesic, Li, Huang & Sormaz, CORROSION/2009 paper 09572, Eq 19-21: the flow
  factor in the CO2 hydration limiting current, which the 2018 manual uses
  (Eq 63) without defining.

The steady-state CO2 and H2S model is implemented: no organic acids, oxygen
or protective iron carbonate and iron sulfide layers (the manual's transient
model). Salt enters only through the ionic strength in the CO2 equilibrium
constants, as in the manual (its H2S constants have no salt term).

With any H2S the anodic and some cathodic kinetics switch to the manual's H2S
forms, so the rate jumps between no H2S and a trace of it, as in the manual's
Figures 15 and 33. Departures from the manual:

* The H2CO3 diffusion coefficient is not given; 2.00e-9 m2/s at 20 °C is used
  (Nesic, Postlethwaite & Olsen, Corrosion 52(4), 1996, the model's basis).
* The reference water viscosity is printed as 1.002 kg/(m s); it is 1.002e-3.
* Hydrogen's partial pressure in the reversible potential is 1 bar (Eq 61) for
  all the cathodic reactions, so that term vanishes.
* Eq 26 prints "Log(Tk)"; it is the natural logarithm (that gives pKa 7.0 at
  25 °C; log10 gives nonsense).
* For H2O reduction with H2S, the text gives a reaction order in H2S of 0.1
  but Eq 77 uses -0.2; Eq 77 is followed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pycorr.core import CorrosionModel, InputError, Polarization, Rate, param
from pycorr.registry import register
from pycorr.thermo import MAX_PRESSURE_BAR

R = 8.314  # J/(mol K)
F = 96485.0  # C/mol
T_REF_K = 293.15
C_REF_MOLAR = 1e-4  # reference H+ and H2CO3 concentration for exchange currents
K_HYD = 2.58e-3  # CO2 hydration equilibrium constant (Eq 12)
D_REF_H = 9.31e-9  # m2/s at 20 °C
D_REF_H2CO3 = 2.00e-9  # m2/s at 20 °C; not in the manual, see module docstring
D_REF_H2S = 1.61e-9  # m2/s at 20 °C (Eq 76)
K_HS_ADSORPTION = 3.5e6  # L/mol, Langmuir constant for HS- on iron (Eq 84)
MU_REF = 1.002e-3  # kg/(m s) at 20 °C
E_REV_FE_V = -0.488  # X-65 steel, V vs SHE
IRON_MOLAR_MASS = 55.845e-3  # kg/mol
IRON_DENSITY = 7870.0  # kg/m3
SECONDS_PER_YEAR = 365 * 24 * 3600
# Pipe correlation of Berger & Hau is for turbulent flow.
MIN_TURBULENT_REYNOLDS = 5000

GEOMETRIES = ("pipe", "rotating_cylinder")
# Default polarization sweep: offsets from the corrosion potential (V), and number of points.
DEFAULT_SWEEP_V = (-0.7, 0.3)
DEFAULT_SWEEP_POINTS = 201


def _arrhenius(enthalpy_j_mol: float, temperature_k: float) -> float:
    return math.exp(-enthalpy_j_mol / R * (1 / temperature_k - 1 / T_REF_K))


def _fahrenheit(temperature_c: float) -> float:
    return temperature_c * 9 / 5 + 32


def co2_solubility(temperature_c: float, ionic_strength: float = 0.0) -> float:
    """Henry's constant Ksol, mol/(L bar) (Eq 11)."""
    tf = _fahrenheit(temperature_c)
    exponent = 2.27 + 5.65e-3 * tf - 8.06e-6 * tf**2 + 0.075 * ionic_strength
    return 14.5 / 1.00258 * 10**-exponent


def h2s_solubility(temperature_c: float) -> float:
    """Henry's constant Ksol(H2S), mol/(L bar) (Eq 25)."""
    tk = temperature_c + 273.15
    return float(
        10 ** -(634.27 + 0.2709 * tk - 0.00011132 * tk**2 - 16719 / tk - 261.9 * math.log10(tk))
    )


def h2s_dissociation(temperature_c: float) -> float:
    """First dissociation constant of H2S, Khs, mol/L (Eq 26; natural log, see docstring)."""
    tk = temperature_c + 273.15
    return float(
        10
        ** (
            782.43945
            + 0.36126 * tk
            - 0.00016722 * tk**2
            - 20565.7315 / tk
            - 142.7417222 * math.log(tk)
        )
    )


def bisulfide_dissociation(temperature_c: float) -> float:
    """Second dissociation constant of H2S, Kbs, mol/L (Eq 27)."""
    tk = temperature_c + 273.15
    return float(10 ** (-23.93 + 0.030446 * tk - 2.4831e-5 * tk**2))


def co2_water_ph(
    temperature_c: float, pressure_bar: float, co2_bar: float, ionic_strength: float = 0.0
) -> float:
    """pH of water in equilibrium with CO2 (Eqs 11-16)."""
    return water_ph(temperature_c, pressure_bar, co2_bar, 0.0, ionic_strength)


def water_ph(
    temperature_c: float,
    pressure_bar: float,
    co2_bar: float,
    h2s_bar: float = 0.0,
    ionic_strength: float = 0.0,
) -> float:
    """pH of water in equilibrium with CO2 and H2S (Eqs 11-16, 19-28, open system).

    Salt only changes the equilibrium constants: its ions balance each other,
    so they drop out of the charge balance (Eq 17).
    """
    tf = _fahrenheit(temperature_c)
    tk = temperature_c + 273.15
    p, i = pressure_bar, ionic_strength
    k_ca = 387.6 * 10 ** -(
        6.41 - 1.594e-3 * tf + 8.52e-6 * tf**2 - 3.07e-5 * p - 0.4772 * i**0.5 + 0.118 * i
    )  # Eq 13
    k_bi = 10 ** -(
        10.61 - 4.97e-3 * tf + 1.331e-5 * tf**2 - 2.624e-5 * p - 1.66 * i**0.5 + 0.34661 * i
    )  # Eq 14
    k_wa = 10 ** -(29.3868 - 0.0737549 * tk + 7.47881e-5 * tk**2)  # Eq 15
    h2co3 = K_HYD * co2_solubility(temperature_c, ionic_strength) * co2_bar
    h2s = h2s_solubility(temperature_c) * h2s_bar
    k_hs, k_bs = h2s_dissociation(temperature_c), bisulfide_dissociation(temperature_c)

    def imbalance(h: float) -> float:  # Eqs 16 and 28 combined, increasing in h
        carbonate = k_ca * h2co3 / h + 2 * k_ca * k_bi * h2co3 / h**2
        sulfide = k_hs * h2s / h + 2 * k_hs * k_bs * h2s / h**2
        return float(h - carbonate - sulfide - k_wa / h)

    low, high = -14.0, 0.0  # log10 of H+ concentration
    for _ in range(200):
        mid = (low + high) / 2
        if imbalance(10**mid) > 0:
            high = mid
        else:
            low = mid
    return -(low + high) / 2


def water_density(temperature_c: float) -> float:
    """kg/m3 (Eq 43)."""
    return 1152.3 - 0.5116 * (temperature_c + 273.15)


def water_viscosity(temperature_c: float) -> float:
    """kg/(m s) (Eq 44)."""
    d = 20 - temperature_c
    return MU_REF * 10 ** ((1.3272 * d - 0.001053 * d**2) / (temperature_c + 105))


def diffusivity(reference: float, temperature_c: float) -> float:
    """Stokes-Einstein temperature correction (Eq 42)."""
    tk = temperature_c + 273.15
    return reference * tk / T_REF_K * MU_REF / water_viscosity(temperature_c)


def mass_transfer_coefficient(
    geometry: str, temperature_c: float, velocity_m_s: float, diameter_m: float, d: float
) -> float:
    """m/s, from the pipe (Eq 41) or rotating cylinder (Eq 40) correlation."""
    rho, mu = water_density(temperature_c), water_viscosity(temperature_c)
    re = rho * velocity_m_s * diameter_m / mu
    sc = mu / (rho * d)
    if geometry == "pipe":
        sh = 0.0165 * re**0.86 * sc**0.33
    else:
        sh = 0.0791 * re**0.7 * sc**0.356
    return float(sh * d / diameter_m)


@register
class Freecorp(CorrosionModel):
    id = "freecorp"
    name = "FREECORP 2.0 (Ohio University, 2018)"
    description = (
        "An electrochemical model of CO2 and H2S corrosion of bare carbon steel. It balances "
        "the reduction of H+, H2CO3, H2S and water against iron dissolution to find the "
        "corrosion potential, and includes the effect of flow on mass transfer. Protective "
        "iron carbonate and iron sulfide layers are not modelled, so the rate is for a clean "
        "surface."
    )
    reference = (
        "Nesic et al., FREECORP 2.0 Theoretical Background and Verification, ICMT, Ohio "
        "University (2018); flow factor from Nesic et al., CORROSION/2009 paper 09572"
    )

    @dataclass(frozen=True)
    class Inputs:
        temperature_c: float = param(
            "Temperature", "°C", above=0, maximum=150, recommended=(1, 120)
        )
        pressure_bar: float = param("Total pressure", "bar", above=0, maximum=MAX_PRESSURE_BAR)
        co2_mol_percent: float = param("CO2 in gas", "mol%", minimum=0, maximum=100)
        h2s_mol_percent: float = param(
            "H2S in gas (1 mol% = 10,000 ppm)", "mol%", default=0.0, minimum=0, maximum=100
        )
        velocity_m_s: float = param(
            "Liquid velocity (or surface speed, for a rotating cylinder)",
            "m/s",
            above=0,
            maximum=100,
            recommended=(0.001, 20),
        )
        diameter_m: float = param("Pipe or cylinder diameter", "m", above=0, recommended=(0.01, 1))
        ph: float | None = param(
            "pH (leave blank to calculate it from the dissolved CO2 and H2S)",
            default=None,
            minimum=0,
            maximum=14,
            recommended=(3, 7),
        )
        ionic_strength_molar: float = param(
            "Ionic strength (1 wt% NaCl is about 0.17)",
            "mol/L",
            default=0.0,
            minimum=0,
            maximum=5,
            recommended=(0, 1),
        )
        geometry: str = param(
            "Flow geometry (a pipe, or a rotating cylinder as used in lab tests)",
            default="pipe",
            choices=GEOMETRIES,
        )

    def calculate(self, inputs: Any) -> Rate:
        kinetics, details, warnings = self._kinetics(inputs)
        e_corr = kinetics.corrosion_potential()
        i_corr = kinetics.anodic(e_corr)
        cathodic = kinetics.cathodic(e_corr)
        mm_per_year = i_corr * IRON_MOLAR_MASS / (2 * F * IRON_DENSITY) * SECONDS_PER_YEAR * 1000
        flow_factor = details.pop("flow_factor")  # listed last, after the currents
        components = {
            **details,
            "corrosion_potential_v_she": e_corr,
            "corrosion_current_a_m2": i_corr,
            **cathodic,
            "h_limiting_current_a_m2": kinetics.i_lim_h,
            "h2co3_limiting_current_a_m2": kinetics.i_lim_h2co3,
            **({"h2s_limiting_current_a_m2": kinetics.i_lim_h2s} if kinetics.i_lim_h2s else {}),
            "flow_factor": flow_factor,
        }
        return Rate(mm_per_year, components, warnings)

    def polarization_curves(self, inputs: Any, potentials: Sequence[float] | None) -> Polarization:
        kinetics, _, warnings = self._kinetics(inputs)
        e_corr = kinetics.corrosion_potential()
        if potentials is None:
            low, high = e_corr + DEFAULT_SWEEP_V[0], e_corr + DEFAULT_SWEEP_V[1]
            step = (high - low) / (DEFAULT_SWEEP_POINTS - 1)
            potentials = [low + k * step for k in range(DEFAULT_SWEEP_POINTS)]
        cathodic = [kinetics.cathodic(e) for e in potentials]
        return Polarization(
            potentials_v=tuple(potentials),
            cathodic={name: tuple(c[name] for c in cathodic) for name in cathodic[0]},
            anodic={"iron_dissolution_a_m2": tuple(kinetics.anodic(e) for e in potentials)},
            corrosion_potential_v=e_corr,
            corrosion_current_a_m2=kinetics.anodic(e_corr),
            reference_electrode="SHE",
            warnings=warnings,
        )

    @staticmethod
    def _kinetics(inputs: Any) -> tuple[_Kinetics, dict[str, float], tuple[str, ...]]:
        """The electrode kinetics, plus water chemistry and flow details for the result."""
        t = inputs.temperature_c
        tk = t + 273.15
        warnings = []
        if inputs.co2_mol_percent + inputs.h2s_mol_percent > 100:
            raise InputError({"h2s_mol_percent": "CO2 and H2S together must be at most 100 mol%"})
        co2_bar = inputs.pressure_bar * inputs.co2_mol_percent / 100
        h2s_bar = inputs.pressure_bar * inputs.h2s_mol_percent / 100
        ph = inputs.ph
        if ph is None:
            ph = water_ph(t, inputs.pressure_bar, co2_bar, h2s_bar, inputs.ionic_strength_molar)
        h = 10**-ph  # mol/L
        co2 = co2_solubility(t, inputs.ionic_strength_molar) * co2_bar  # mol/L, Eq 2
        h2co3 = K_HYD * co2  # mol/L, Eq 4
        h2s = h2s_solubility(t) * h2s_bar  # mol/L, Eq 20
        bisulfide = h2s_dissociation(t) * h2s / h  # mol/L, Eq 22
        sour = h2s > 0
        if sour:
            warnings.append(
                "Iron sulfide layers are not modelled, so this is the rate on a clean surface. "
                "Over long exposures, the manual found the model over-predicts sour corrosion "
                "10 to 50 times"
            )

        d_h = diffusivity(D_REF_H, t)
        d_h2co3 = diffusivity(D_REF_H2CO3, t)
        flow = (inputs.geometry, t, inputs.velocity_m_s, inputs.diameter_m)
        km_h = mass_transfer_coefficient(*flow, d_h)
        km_h2co3 = mass_transfer_coefficient(*flow, d_h2co3)
        km_h2s = mass_transfer_coefficient(*flow, diffusivity(D_REF_H2S, t))
        reynolds = water_density(t) * inputs.velocity_m_s * inputs.diameter_m / water_viscosity(t)
        if inputs.geometry == "pipe" and reynolds < MIN_TURBULENT_REYNOLDS:
            warnings.append(
                f"The Reynolds number ({reynolds:,.0f}) is below {MIN_TURBULENT_REYNOLDS}, but "
                "the pipe mass transfer correlation assumes turbulent flow"
            )

        # Limiting currents, A/m2 (concentrations converted to mol/m3).
        i_lim_h = km_h * F * h * 1000  # Eq 39
        k_hyd_forward = 10 ** (329.85 - 110.541 * math.log10(tk) - 17265.4 / tk)  # Eq 64, 1/s
        reaction_layer = math.sqrt(d_h2co3 * K_HYD / k_hyd_forward)  # 2009 Eq 21
        mass_transfer_layer = d_h2co3 / km_h2co3  # 2009 Eq 20
        flow_factor = 1 / math.tanh(mass_transfer_layer / reaction_layer)  # 2009 Eq 19
        i_lim_h2co3 = (
            flow_factor * F * co2 * 1000 * math.sqrt(d_h2co3 * K_HYD * k_hyd_forward)
        )  # Eq 63

        h_ratio = h / C_REF_MOLAR
        if sour:
            h2s_ratio = h2s / C_REF_MOLAR
            coverage = K_HS_ADSORPTION * bisulfide / (1 + K_HS_ADSORPTION * bisulfide)  # Eq 84
            i0_h2o = 1e-6 * h2s_ratio**-0.2 * h_ratio**-0.5 * _arrhenius(90e3, tk)  # Eq 77
            i0_h2co3_ref = 0.0028  # section 3.4.1: 4 times lower with H2S
            i0_h2s = 6e-4 * h2s_ratio**0.5 * h_ratio**-0.5 * _arrhenius(60e3, tk)  # Eq 73
            i0_fe = 0.25 * coverage * _arrhenius(37.5e3, tk)  # Eq 83
        else:
            i0_h2o = 2e-5 * h_ratio**-0.5 * _arrhenius(30e3, tk)  # Eq 46
            i0_h2co3_ref = 0.014  # Eq 62
            i0_h2s = 0.0
            i0_fe = 1.0 * _arrhenius(37.5e3, tk)  # section 3.2.2
        kinetics = _Kinetics(
            # Exchange currents, A/m2.
            i0_h=0.03 * h_ratio**0.5 * _arrhenius(30e3, tk),  # Eq 38
            i0_h2o=i0_h2o,
            i0_h2co3=(
                i0_h2co3_ref * (h2co3 / C_REF_MOLAR) ** 0.5 * h_ratio**-0.5 * _arrhenius(50e3, tk)
            ),
            i0_h2s=i0_h2s,
            i0_fe=i0_fe,
            i_lim_h=i_lim_h,
            i_lim_h2co3=i_lim_h2co3,
            i_lim_h2s=km_h2s * F * h2s * 1000,  # Eq 74
            b_c=2.303 * R * tk / (0.5 * F),  # Eq 36, V/decade
            b_a=2.303 * R * tk / (1.5 * F),  # Eq 52
            e_rev_h=-2.303 * R * tk / F * ph,  # Eq 37 with p_H2 = 1 bar
        )
        details = {
            "co2_partial_pressure_bar": co2_bar,
            "ph": ph,
            "dissolved_co2_mol_l": co2,
            **(
                {
                    "h2s_partial_pressure_bar": h2s_bar,
                    "dissolved_h2s_mol_l": h2s,
                    "bisulfide_mol_l": bisulfide,
                    "bisulfide_coverage": coverage,
                }
                if sour
                else {}
            ),
            "reynolds_number": reynolds,
            "flow_factor": flow_factor,
        }
        return kinetics, details, tuple(warnings)


@dataclass(frozen=True)
class _Kinetics:
    """Current of each electrode reaction at a potential (V vs SHE), in A/m²."""

    i0_h: float
    i0_h2o: float
    i0_h2co3: float
    i0_h2s: float
    i0_fe: float
    i_lim_h: float
    i_lim_h2co3: float
    i_lim_h2s: float
    b_c: float
    b_a: float
    e_rev_h: float

    def cathodic(self, e: float) -> dict[str, float]:
        """H2S reduction is listed only when there is H2S."""
        tafel = 10 ** (-(e - self.e_rev_h) / self.b_c)
        currents = {
            "h_reduction_a_m2": _limited(self.i0_h * tafel, self.i_lim_h),  # Eq 34
            "h2co3_reduction_a_m2": _limited(self.i0_h2co3 * tafel, self.i_lim_h2co3),
        }
        if self.i_lim_h2s:
            currents["h2s_reduction_a_m2"] = _limited(self.i0_h2s * tafel, self.i_lim_h2s)  # Eq 70
        currents["h2o_reduction_a_m2"] = self.i0_h2o * tafel  # Eq 45
        return currents

    def anodic(self, e: float) -> float:
        return float(self.i0_fe * 10 ** ((e - E_REV_FE_V) / self.b_a))  # Eq 66

    def corrosion_potential(self) -> float:
        """Eq 68, by bisection: anodic minus cathodic current increases with potential."""
        low, high = -2.0, 1.0
        for _ in range(200):
            mid = (low + high) / 2
            if self.anodic(mid) > sum(self.cathodic(mid).values()):
                high = mid
            else:
                low = mid
        return (low + high) / 2


def _limited(charge_transfer: float, limiting: float) -> float:
    """Charge transfer and mass transfer in series; zero when the reactant is absent."""
    if charge_transfer == 0 or limiting == 0:
        return 0.0
    return 1 / (1 / charge_transfer + 1 / limiting)
