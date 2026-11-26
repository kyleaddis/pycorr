"""CO2 thermodynamics shared between models. T in Celsius, pressure in bar."""

from pycorr.units import TemperatureConverter

MAX_FUGACITY_PRESSURE_BAR = 250.0
# Highest total pressure any model accepts: the top of the range in de Waard,
# Lotz & Milliams 1991 (Figure 3) and of NeqSim's NORSOK M-506 fugacity input.
MAX_PRESSURE_BAR = 1000.0


def co2_fugacity_coefficient(temperature_c: float, pressure_bar: float) -> float:
    """log10(phi) = P (0.0031 - 1.4/T).

    Smith & de Waard 2005, Eq 3; the same as Fsystem in de Waard, Lotz & Milliams
    1991, Eq 3. P is capped at 250 bar as in NORSOK M-506.
    """
    temperature_k = TemperatureConverter.celsius_to_kelvin(temperature_c)
    pressure = min(pressure_bar, MAX_FUGACITY_PRESSURE_BAR)
    return float(10 ** (pressure * (0.0031 - 1.4 / temperature_k)))


def co2_fugacity(temperature_c: float, pressure_bar: float, co2_mol_percent: float) -> float:
    """CO2 fugacity in bar."""
    partial_pressure = pressure_bar * co2_mol_percent / 100
    return partial_pressure * co2_fugacity_coefficient(temperature_c, pressure_bar)
