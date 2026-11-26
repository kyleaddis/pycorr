class TemperatureConverter:
    """Utility class for temperature conversions in pycorr."""

    @staticmethod
    def fahrenheit_to_celsius(temp_f: float) -> float:
        """Converts Fahrenheit to Celsius."""
        return (temp_f - 32) * 5 / 9

    @staticmethod
    def celsius_to_kelvin(temp_c: float) -> float:
        """Converts Celsius to Kelvin."""
        return temp_c + 273.15

    @staticmethod
    def to_standard(value: float, unit: str) -> float:
        """
        Main entry point for the library.
        Ensures output is always in Celsius for the internal engines.
        """
        unit = unit.lower().strip()
        if unit in ["c", "celsius"]:
            return value
        if unit in ["f", "fahrenheit"]:
            return TemperatureConverter.fahrenheit_to_celsius(value)
        if unit in ["k", "kelvin"]:
            return value - 273.15
        raise ValueError(f"Unsupported temperature unit: {unit}")


_BAR_PER_UNIT = {"bar": 1.0, "psi": 0.0689475729, "kpa": 0.01, "mpa": 10.0, "atm": 1.01325}


def pressure_to_bar(value: float, unit: str) -> float:
    """Converts an absolute pressure to bar."""
    try:
        return value * _BAR_PER_UNIT[unit.lower().strip()]
    except KeyError:
        raise ValueError(f"Unsupported pressure unit: {unit}") from None


def mm_per_year_to_mpy(rate: float) -> float:
    """Converts mm/year to mils per year (1 mil = 0.0254 mm)."""
    return rate / 0.0254
