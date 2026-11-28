"""FREECORP 2.0 steady-state electrochemical model for aqueous CO2 (Ohio University ICMT).

Written from the published equations, not from FREECORP's code (which is
GPL-licensed; none of it is used here, so this module is Apache-2.0 like the
rest of pycorr). FREECORP is a trademark of Ohio University; pycorr is not
affiliated with or endorsed by Ohio University or its ICMT. Sources:

* Nesic, Zheng, Jing, Navabzadeh Esmaeely & Ma, "FREECORP 2.0: Theoretical
  Background and Verification", ICMT, Ohio University, 2018: Eqs 11-16 (water
  chemistry), 34-46 (H+ and H2O reduction, mass transfer), 57-68 (H2CO3
  reduction, iron dissolution, mixed potential).
* Nesic, Li, Huang & Sormaz, CORROSION/2009 paper 09572, Eq 19-21: the flow
  factor in the CO2 hydration limiting current, which the 2018 manual uses
  (Eq 63) without defining.

Only the CO2 part is implemented: no H2S, organic acids, oxygen or protective
iron carbonate layers (the manual's transient model). Salt enters only through
the ionic strength in the equilibrium constants, as in the manual. Departures
from the manual:

* The H2CO3 diffusion coefficient is not given; 2.00e-9 m2/s at 20 °C is used
  (Nesic, Postlethwaite & Olsen, Corrosion 52(4), 1996, the model's basis).
* The reference water viscosity is printed as 1.002 kg/(m s); it is 1.002e-3.
* Hydrogen's partial pressure in the reversible potential is 1 bar (Eq 61) for
  all three cathodic reactions, so that term vanishes.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pycorr.core import CorrosionModel, Polarization, Rate, param
from pycorr.registry import register
from pycorr.thermo import MAX_PRESSURE_BAR

R = 8.314  # J/(mol K)
F = 96485.0  # C/mol
T_REF_K = 293.15
C_REF_MOLAR = 1e-4  # reference H+ and H2CO3 concentration for exchange currents
K_HYD = 2.58e-3  # CO2 hydration equilibrium constant (Eq 12)
D_REF_H = 9.31e-9  # m2/s at 20 °C
D_REF_H2CO3 = 2.00e-9  # m2/s at 20 °C; not in the manual, see module docstring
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


def co2_water_ph(
    temperature_c: float, pressure_bar: float, co2_bar: float, ionic_strength: float = 0.0
) -> float:
    """pH of water in equilibrium with CO2 (Eqs 11-16).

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

    def imbalance(h: float) -> float:  # Eq 16, increasing in h
        return float(h - k_ca * h2co3 / h - 2 * k_ca * k_bi * h2co3 / h**2 - k_wa / h)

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
        "Mechanistic electrochemical CO2 corrosion rate of bare carbon steel: H+, H2CO3 and "
        "water reduction balanced against iron dissolution at the corrosion potential. "
        "Includes flow through mass transfer. No protective iron carbonate scale, so it gives "
        "the rate on a clean surface."
    )
    reference = (
        "Nesic et al., FREECORP 2.0 Theoretical Background and Verification, ICMT, Ohio "
        "University (2018), Eqs 11-68; flow factor from Nesic et al., CORROSION/2009 paper 09572"
    )

    @dataclass(frozen=True)
    class Inputs:
        temperature_c: float = param(
            "Temperature", "°C", above=0, maximum=150, recommended=(1, 120)
        )
        pressure_bar: float = param("Total pressure", "bar", above=0, maximum=MAX_PRESSURE_BAR)
        co2_mol_percent: float = param("CO2 in gas", "mol%", above=0, maximum=100)
        velocity_m_s: float = param(
            "Liquid velocity (surface speed for a rotating cylinder)",
            "m/s",
            above=0,
            maximum=100,
            recommended=(0.001, 20),
        )
        diameter_m: float = param("Pipe or cylinder diameter", "m", above=0, recommended=(0.01, 1))
        ph: float | None = param(
            "Actual pH (default: pH of water and CO2 only)",
            default=None,
            minimum=0,
            maximum=14,
            recommended=(3, 7),
        )
        ionic_strength_molar: float = param(
            "Ionic strength (about 0.17 per 1 wt% NaCl)",
            "mol/L",
            default=0.0,
            minimum=0,
            maximum=5,
            recommended=(0, 1),
        )
        geometry: str = param(
            "Flow geometry: pipe flow, or a rotating cylinder as in laboratory tests",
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
        co2_bar = inputs.pressure_bar * inputs.co2_mol_percent / 100
        ph = inputs.ph
        if ph is None:
            ph = co2_water_ph(t, inputs.pressure_bar, co2_bar, inputs.ionic_strength_molar)
        h = 10**-ph  # mol/L
        co2 = co2_solubility(t, inputs.ionic_strength_molar) * co2_bar  # mol/L, Eq 2
        h2co3 = K_HYD * co2  # mol/L, Eq 4

        d_h = diffusivity(D_REF_H, t)
        d_h2co3 = diffusivity(D_REF_H2CO3, t)
        flow = (inputs.geometry, t, inputs.velocity_m_s, inputs.diameter_m)
        km_h = mass_transfer_coefficient(*flow, d_h)
        km_h2co3 = mass_transfer_coefficient(*flow, d_h2co3)
        reynolds = water_density(t) * inputs.velocity_m_s * inputs.diameter_m / water_viscosity(t)
        if inputs.geometry == "pipe" and reynolds < MIN_TURBULENT_REYNOLDS:
            warnings.append(
                f"Reynolds number {reynolds:.3g} is below {MIN_TURBULENT_REYNOLDS}: the pipe "
                "mass transfer correlation is for turbulent flow"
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

        kinetics = _Kinetics(
            # Exchange currents, A/m2 (Eqs 38, 46, 62 and section 3.2.2).
            i0_h=0.03 * (h / C_REF_MOLAR) ** 0.5 * _arrhenius(30e3, tk),
            i0_h2o=2e-5 * (h / C_REF_MOLAR) ** -0.5 * _arrhenius(30e3, tk),
            i0_h2co3=(
                0.014
                * (h2co3 / C_REF_MOLAR) ** 0.5
                * (h / C_REF_MOLAR) ** -0.5
                * _arrhenius(50e3, tk)
            ),
            i0_fe=1.0 * _arrhenius(37.5e3, tk),
            i_lim_h=i_lim_h,
            i_lim_h2co3=i_lim_h2co3,
            b_c=2.303 * R * tk / (0.5 * F),  # Eq 36, V/decade
            b_a=2.303 * R * tk / (1.5 * F),  # Eq 52
            e_rev_h=-2.303 * R * tk / F * ph,  # Eq 37 with p_H2 = 1 bar
        )
        details = {
            "co2_partial_pressure_bar": co2_bar,
            "ph": ph,
            "dissolved_co2_mol_l": co2,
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
    i0_fe: float
    i_lim_h: float
    i_lim_h2co3: float
    b_c: float
    b_a: float
    e_rev_h: float

    def cathodic(self, e: float) -> dict[str, float]:
        tafel = 10 ** (-(e - self.e_rev_h) / self.b_c)
        return {
            "h_reduction_a_m2": 1 / (1 / (self.i0_h * tafel) + 1 / self.i_lim_h),  # Eq 34
            "h2co3_reduction_a_m2": 1 / (1 / (self.i0_h2co3 * tafel) + 1 / self.i_lim_h2co3),
            "h2o_reduction_a_m2": self.i0_h2o * tafel,  # Eq 45
        }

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
