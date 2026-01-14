import numpy as np

def calculate_fugacity_coefficient(temp_c, pressure_bar):
    """
    Calculates the CO2 fugacity coefficient (phi).
    A common simplified correlation for CO2 in water-gas systems.
    """
    temp_k = temp_c + 273.15
    # Empirical correlation for ln(phi)
    ln_phi = pressure_bar * (0.0031 - (1.4 / temp_k))
    return np.exp(ln_phi)

def get_co2_fugacity(temp_c, pressure_bar, co2_molar_fraction):
    """Returns fCO2 = P_total * y_CO2 * phi"""
    p_co2 = pressure_bar * co2_molar_fraction
    phi = calculate_fugacity_coefficient(temp_c, pressure_bar)
    return p_co2 * phi