import pytest

from pycorr.units import TemperatureConverter, mm_per_year_to_mpy, pressure_to_bar


def test_fahrenheit_to_celsius():
    # Common reference points
    assert TemperatureConverter.fahrenheit_to_celsius(32) == 0.0
    assert TemperatureConverter.fahrenheit_to_celsius(212) == 100.0
    assert TemperatureConverter.fahrenheit_to_celsius(-40) == -40.0


def test_celsius_to_kelvin():
    assert TemperatureConverter.celsius_to_kelvin(0) == 273.15
    assert TemperatureConverter.celsius_to_kelvin(100) == 373.15


def test_to_standard_interface():
    # Test that the wrapper correctly routes units
    assert TemperatureConverter.to_standard(100, "C") == 100.0
    assert TemperatureConverter.to_standard(68, "F") == pytest.approx(20.0)
    assert TemperatureConverter.to_standard(300, "Kelvin") == pytest.approx(26.85)


def test_unsupported_unit():
    with pytest.raises(ValueError):
        TemperatureConverter.to_standard(100, "Rankine")


def test_pressure_to_bar():
    assert pressure_to_bar(14.5038, "psi") == pytest.approx(1.0, rel=1e-5)
    assert pressure_to_bar(1, "MPa") == 10
    with pytest.raises(ValueError):
        pressure_to_bar(1, "furlong")


def test_mm_per_year_to_mpy():
    assert mm_per_year_to_mpy(0.0254) == pytest.approx(1.0)
