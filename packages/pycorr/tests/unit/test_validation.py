from dataclasses import replace
from pathlib import Path

import pytest

from pycorr.cli import main
from pycorr.models import dewaard
from pycorr.validation import coverage, load_cases, markdown_report, validate

CHECKS = validate()


JUDGED = [c for c in CHECKS if c.passed is not None]


@pytest.mark.parametrize("check", JUDGED, ids=lambda c: f"{c.case.id}-{c.expectation.name}")
def test_reproduces_published_value(check):
    e = check.expectation
    assert check.passed, f"{check.case.source}: printed {e.printed}, calculated {check.calculated}"


def test_unjudged_comparisons_are_reported():
    info = [c for c in CHECKS if c.passed is None]
    assert info
    # Calculations are judged unless an input is unknown, which the basis must say.
    for c in info:
        assert c.case.kind == "measured" or "not judged" in c.expectation.basis
    assert "| info |" in markdown_report(CHECKS)


def test_cases_have_sources():
    for case in load_cases():
        assert case.source and case.locator and case.url.startswith("https://")
        assert all(e.basis for e in case.expect)


def test_coverage_does_not_overclaim():
    status = coverage(CHECKS)
    assert "from its authors" in status["dewaard-1991"]
    assert status["dewaard-1995"].startswith("Not validated, as none of the measured rates")
    without_author = [c for c in CHECKS if c.case.kind != "author"]
    assert "other software" in coverage(without_author)["dewaard-1991"]
    broken = [replace(c, calculated=0.0) for c in CHECKS]
    assert coverage(broken)["dewaard-1991"].startswith("FAILS")


def test_nomogram_detects_wrong_scale_sign(monkeypatch, capsys):
    correct = dewaard._scale_factor

    def wrong_sign(t, f, exponent=0.6):  # log F = 2400/T + n log f - 6.7
        return correct(t, f, exponent) * f ** (2 * exponent)

    monkeypatch.setattr(dewaard, "_scale_factor", wrong_sign)
    failed = {c.expectation.quantity for c in validate() if c.passed is False}
    assert failed == {"scale_factor", "rate_mm_per_year"}
    assert main(["validate"]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_passes(capsys):
    assert main(["validate"]) == 0
    assert "Not validated" in capsys.readouterr().out


def test_report_is_current():
    report = Path(__file__).parents[2] / "docs" / "VALIDATION.md"
    assert report.read_text(encoding="utf-8") == markdown_report()


def test_bad_case_files_fail_clearly(tmp_path):
    case = """[[case]]
id = "x"
model = "dewaard-1991"
kind = "author"
source = "s"
locator = "l"
url = "https://example.com"
inputs = { temperature_c = 25, pressure_bar = 1, co2_mol_percent = 100 }
expect = [{ quantity = "QUANTITY", printed = PRINTED, basis = "b" }]

[[gap]]
model = "dewaard-1991"
text = "custom gap"
"""
    typo = tmp_path / "typo.toml"
    typo.write_text(case.replace("QUANTITY", "scale_facter").replace("PRINTED", "1"))
    with pytest.raises(ValueError, match="x: dewaard-1991 has no result named scale_facter"):
        validate(load_cases(typo))

    zero = tmp_path / "zero.toml"
    zero.write_text(case.replace("QUANTITY", "ph_factor").replace("PRINTED", "0"))
    report = markdown_report(validate(load_cases(zero)), zero)
    assert "| n/a |" in report and "custom gap" in report
    assert "NORSOK" not in report.split("## Gaps")[1]
