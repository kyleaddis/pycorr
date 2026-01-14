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