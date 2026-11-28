"""Comparing models with published results (see data/validation.toml)."""

from __future__ import annotations

import math
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from pycorr.registry import list_models, polarization, predict

KINDS = ("author", "worked-example", "independent", "measured")
# Kinds that show a model agrees with its authors or with reality. The others
# only show that the arithmetic agrees with someone else's.
PRIMARY_KINDS = ("author", "measured")


@dataclass(frozen=True)
class Expectation:
    quantity: str
    printed: float
    basis: str
    low: float | None = None
    high: float | None = None
    # A point on a polarization curve: the current at this potential (V vs SHE).
    potential_v: float | None = None

    @property
    def name(self) -> str:
        """The quantity, with the potential for a point on a polarization curve."""
        if self.potential_v is None:
            return self.quantity
        return f"{self.quantity} at {self.potential_v:+.4g} V"

    @property
    def judged(self) -> bool:
        """False when the source gives no uncertainty, so there is no pass or fail."""
        return self.low is not None and self.high is not None


@dataclass(frozen=True)
class Case:
    id: str
    model: str
    kind: str
    source: str
    locator: str
    url: str
    inputs: dict[str, Any]
    expect: tuple[Expectation, ...]


@dataclass(frozen=True)
class Check:
    """One published number beside the calculated one."""

    case: Case
    expectation: Expectation
    calculated: float

    @property
    def passed(self) -> bool | None:
        """None when the comparison is reported but not judged."""
        e = self.expectation
        if e.low is None or e.high is None:
            return None
        return e.low <= self.calculated <= e.high

    @property
    def label(self) -> str:
        return {True: "pass", False: "FAIL", None: "info"}[self.passed]

    @property
    def difference_percent(self) -> float:
        """NaN when the printed value is zero."""
        if self.expectation.printed == 0:
            return math.nan
        return 100 * (self.calculated / self.expectation.printed - 1)

    @property
    def difference_text(self) -> str:
        """To one decimal place, without a sign on zero (so reports match across platforms)."""
        if math.isnan(self.difference_percent):
            return "n/a"
        return f"{round(self.difference_percent, 1) + 0.0:+.1f}%"


def _document(path: Path | None) -> dict[str, Any]:
    source = path or files("pycorr") / "data" / "validation.toml"
    return tomllib.loads(source.read_text(encoding="utf-8"))


def load_cases(path: Path | None = None) -> list[Case]:
    """Cases from a TOML file (default: those shipped with pycorr)."""
    cases = []
    for raw in _document(path).get("case", []):
        case = Case(**{**raw, "expect": tuple(Expectation(**e) for e in raw["expect"])})
        if case.kind not in KINDS:
            raise ValueError(f"{case.id}: unknown kind '{case.kind}'")
        for e in case.expect:
            if (e.low is None) != (e.high is None):
                raise ValueError(f"{case.id}: {e.quantity} needs both low and high, or neither")
            if e.low is not None and e.high is not None and not e.low <= e.printed <= e.high:
                raise ValueError(f"{case.id}: {e.quantity} interval excludes the printed value")
        cases.append(case)
    return cases


def validate(cases: Sequence[Case] | None = None) -> list[Check]:
    """Run every case."""
    checks: list[Check] = []
    for case in load_cases() if cases is None else cases:
        result = predict(case.model, **case.inputs)
        values = {**result.components, "rate_mm_per_year": result.rate_mm_per_year}
        points = [e for e in case.expect if e.potential_v is not None]
        curves: dict[str, list[float]] = {}
        if points:
            potentials = [e.potential_v for e in points if e.potential_v is not None]
            sweep = polarization(case.model, potentials, **case.inputs)
            if sweep.reference_electrode != "SHE":
                electrode = sweep.reference_electrode
                raise ValueError(f"{case.id}: potentials are vs SHE, not {electrode}")
            curves = {
                **{k: list(v) for k, v in sweep.cathodic.items()},
                **{k: list(v) for k, v in sweep.anodic.items()},
                "total_cathodic_a_m2": list(sweep.total_cathodic),
                "total_anodic_a_m2": list(sweep.total_anodic),
            }
        unknown = [
            e.quantity
            for e in case.expect
            if e.quantity not in (values if e.potential_v is None else curves)
        ]
        if unknown:
            raise ValueError(f"{case.id}: {case.model} has no result named {', '.join(unknown)}")
        for e in case.expect:
            if e.potential_v is None:
                checks.append(Check(case, e, values[e.quantity]))
            else:
                checks.append(Check(case, e, curves[e.quantity][points.index(e)]))
    return checks


def coverage(checks: Sequence[Check]) -> dict[str, str]:
    """How far each registered model's corrosion rate has been validated."""
    status = {}
    for model in list_models():
        rates = [
            c
            for c in checks
            if c.case.model == model.id
            and c.expectation.quantity == "rate_mm_per_year"
            and c.passed is not None
        ]
        if any(c.passed is False for c in checks if c.case.model == model.id):
            status[model.id] = "FAILS a published case"
        elif any(c.case.kind in PRIMARY_KINDS for c in rates):
            status[model.id] = "Reproduces published rates from its authors or from experiments"
        elif rates:
            status[model.id] = "Matches other software, but not yet any published rate"
        elif any(c.case.model == model.id and c.case.kind == "measured" for c in checks):
            status[model.id] = (
                "Not validated, as none of the measured rates it is compared with "
                "can give a pass or fail"
            )
        else:
            status[model.id] = "Not validated, as there is no published rate to compare with"
    return status


def markdown_report(checks: Sequence[Check] | None = None, path: Path | None = None) -> str:
    """The report in docs/VALIDATION.md, for the cases and gaps in ``path``.

    ``path`` defaults to the cases shipped with pycorr; pass the same file the
    checks came from so the gaps match.
    """
    if checks is None:
        checks = validate(load_cases(path))
    lines = [
        "# Validation",
        "",
        "Generated by `pycorr validate --markdown`. Do not edit; change",
        "`src/pycorr/data/validation.toml` instead.",
        "",
        "## Coverage",
        "",
        "| Model | Corrosion rate |",
        "| --- | --- |",
        *(f"| {model} | {text} |" for model, text in coverage(checks).items()),
        "",
        "## Published results",
        "",
        "`info` rows compare with values that have no stated uncertainty and are not judged.",
        "",
        "| Case | Kind | Quantity | Printed | pycorr | Difference | Accepted | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for c in checks:
        e = c.expectation
        accepted = f"{e.low:.8g} to {e.high:.8g}" if e.judged else "n/a"
        result = "**FAIL**" if c.passed is False else c.label
        lines.append(
            f"| {c.case.id} | {c.case.kind} | {e.name} | {e.printed:.8g} "
            f"| {c.calculated:.8g} | {c.difference_text} | {accepted} | {result} |"
        )
    lines += ["", "## Sources", ""]
    for case in dict.fromkeys(c.case.id for c in checks):
        group = [c for c in checks if c.case.id == case]
        first = group[0].case
        inputs = ", ".join(f"{k}={v}" for k, v in first.inputs.items())
        lines += [
            f"### {case}",
            "",
            f"{first.source}. [{first.locator}]({first.url})",
            "",
            f"Model `{first.model}` with `{inputs}`.",
            "",
            *(f"- {c.expectation.name}: {c.expectation.basis}" for c in group),
            "",
        ]
    lines += ["## Gaps", ""]
    lines += [f"- **{g['model']}**: {g['text']}" for g in _document(path).get("gap", [])]
    return "\n".join(lines) + "\n"
